import sys
import inspect

import getpass
import json
import os
import pathlib
import pickle
import re
import threading
import time
import weakref
import logging
import urllib.parse

import requests
import bs4

logger = logging.getLogger(__name__)


class Error(Exception):
    """An error that ends pt-cli: the message goes to stderr and the exit code is exit_code"""
    exit_code = 1

    def __init__(self, msg, status=None):
        # With the HTTP status of the API's answer, when there is one
        name = f"{type(self).__name__} (HTTP {status})" if status else type(self).__name__
        if isinstance(msg, list):
            self.args = (f"{name}: \n{chr(10).join(msg)}",)
        else:
            self.args = (f"{name}: {msg}",)
        sys.stderr.write(f"{self.args[0]}\n")
        sys.exit(self.exit_code)

class BadRequestError(Error):
    """The API refused the request (4xx): fix what the message says"""

class ConflictError(BadRequestError):
    """The request conflicts with what the database holds (409), e.g. readsets already ingested"""

class ServerError(BadRequestError):
    """The API or its database failed (5xx), not the request: report the message and its reference"""
    exit_code = 7


def refused_error(status):
    """The Error for an API answer with this HTTP status"""
    if status and status >= 500:
        return ServerError
    if status == 409:
        return ConflictError
    return BadRequestError

class NotLoggedInError(Error):
    """The API needs a token and pt-cli has none that works: run 'pt-cli login'"""
    exit_code = 3

class BusyError(Error):
    """The database stayed busy with other writes for longer than --retry-for: nothing was done"""
    exit_code = 5

class NotAllowedError(Error):
    """The token is valid but its groups don't give the role the route needs"""
    exit_code = 4


class WrongUrlError(Error):
    """No API answers at --url-root, the connection failed, or the path isn't one of its routes"""
    exit_code = 6


# Seconds before pt-cli says it is still waiting for the API, then how often it updates the count
WAIT_NOTICE, WAIT_UPDATE = 5, 5
# Seconds to open the connection; no limit on the answer: a long ingest is normal (Ctrl-C stops waiting)
CONNECT_TIMEOUT = 15
STOPPED_READ = ("The API may still work on this request for a while (a query stops after 2 minutes at most); "
                "sending it again is safe.")
STOPPED_WRITE = ("The API will still finish this write: check what it did (e.g. with route or digest) before "
                 "sending it again.")


def default_token_file(url_root):
    """
    ~/.config/pt_cli/tokens/<host>.json for an https API, <scheme>_<host>.json otherwise: an http address never gets
    the token of the https one. A port's ':' becomes '_' (not valid in Windows file names).
    """
    parsed = urllib.parse.urlparse(url_root)
    host = (parsed.netloc or "default").replace(":", "_")
    name = host if parsed.scheme in ("https", "") else f"{parsed.scheme}_{host}"
    return pathlib.Path(f"~/.config/pt_cli/tokens/{name}.json").expanduser()


class waiting_notice:
    """While a request runs, in a terminal: 'Waiting for the API: 15 s' on stderr, cleared at the end."""

    def __enter__(self):
        self.done = threading.Event()
        self.shown = False
        if sys.stderr.isatty():
            self.thread = threading.Thread(target=self.show, daemon=True)
            self.thread.start()
        return self

    def show(self):
        start = time.monotonic()
        if self.done.wait(WAIT_NOTICE):
            return
        while not self.done.is_set():
            self.shown = True
            sys.stderr.write(f"\rWaiting for the API: {int(time.monotonic() - start)} s (Ctrl-C stops waiting)")
            sys.stderr.flush()
            self.done.wait(WAIT_UPDATE)

    def __exit__(self, *exc):
        self.done.set()
        if getattr(self, "thread", None):
            # It may be writing its last count: wait for it, or that line would stay after the clear
            self.thread.join()
        if self.shown:
            sys.stderr.write("\r" + " " * 60 + "\r")
            sys.stderr.flush()
        return False


URL_HINT = ("Check --url-root (or url_root in ~/.config/pt_cli/connect.yaml): the API's address alone, "
            "e.g. https://project-tracking.c3g-app.sd4h.ca")


class BearerToken():
    """
    The COmanage token of an API with AUTH_MODE 'oidc'. pt-cli logs in with a device code through the API's
    /auth/* routes, which add the API's client secret: pt-cli never holds a secret. The token is cached in
    token_file, one file per API.
    """
    # Any value: the API sends its own client id to COmanage
    CLIENT_ID = 'pt-cli'

    def __init__(self, root, token_file):
        self.root = root
        self.token_file = token_file
        self._session = None

    def session(self):
        if self._session is None:
            try:
                from c3g_oidc.client import DeviceCodeSession
            except ImportError:
                raise Error("This API needs c3g-oidc, which pt-cli requires: reinstall pt-cli (pip install .)")
            self._session = DeviceCodeSession(
                self.root,
                self.CLIENT_ID,
                str(self.token_file),
                display=lambda message: sys.stderr.write(f"{message}\n"),
                device_authorization_endpoint=f"{self.root}/auth/device_authorization",
                token_endpoint=f"{self.root}/auth/token",
            )
        return self._session

    @staticmethod
    def interactive():
        """Someone can open the login URL: stderr is a terminal (not a cron job)"""
        return sys.stdin.isatty() and sys.stderr.isatty()

    def login(self):
        """Log in with a device code; return the access token"""
        session = self.session()
        from c3g_oidc.client import DeviceLoginError
        try:
            return session.login()
        except (DeviceLoginError, requests.RequestException, ValueError, KeyError) as error:
            raise NotLoggedInError(f"Login failed: {error}")

    def access_token(self, login=False):
        """
        The cached token, refreshed when it expired, or None without one. With login, log in when there is no
        usable token and someone is at the terminal.
        """
        if not os.path.exists(self.token_file) and not login:
            return None
        session = self.session()
        from c3g_oidc.client import DeviceLoginError
        try:
            return session.get_access_token(interactive=False)
        # An empty or corrupt token file, or a refresh answer without a token: as without a token (exit 3)
        except (DeviceLoginError, requests.RequestException, ValueError, KeyError, OSError):
            if login and self.interactive():
                return self.login()
            return None

    def headers(self):
        token = self.access_token()
        return {'Authorization': f'Bearer {token}'} if token else {}

    def logout(self):
        """Forget the cached token; return whether there was one"""
        existed = os.path.exists(self.token_file)
        if existed:
            os.remove(self.token_file)
        return existed

class Warning(Exception):
    """docstring for Warning"""
    def __init__(self, msg):
        if isinstance(msg, list):
            self.args = (f"{type(self).__name__}: \n{chr(10).join(msg)}",)
        else:
            self.args = (f"{type(self).__name__}: {msg}",)

class BadRequestWarning(Warning):
    """docstring for BadRequestError"""

class OAuthNego():
    """
    The base class to create python client that is able to
    get the oauth-proxy token/cookie
    """


    CSRF = "_oauth2_proxy_csrf"
    REDIRECT = 'redirect_uri'
    AUTH_SESSION_ID = 'AUTH_SESSION_ID'
    AUTH_SESSION_ID_LEGACY = 'AUTH_SESSION_ID_LEGACY'
    KC_RESTART = 'KC_RESTART'
    PARAMS = ['session_code', 'execution', 'client_id', 'tab_id']

    def __init__(self, root, session_file, token_file=None):
        self.root = root.strip('/')
        self.token = BearerToken(self.root, token_file or default_token_file(self.root))
        self.cookies = {}
        self.user = None
        self.password = None
        self.quiet = False
        # Seconds a write refused because its database is busy (503 with Retry-After) is retried for; 0: never
        self.retry_for = 600
        # Initialise session from file
        self.session_file = session_file
        # if session_file.is_file():
        try:
            self.s = self.load_session(session_file)
        except (EOFError, FileNotFoundError) as e:
            self.s = requests.sessions.Session()

        data_type = None

    @classmethod
    def save_session(cls, file, session):
        with open(file, 'wb', buffering=0) as fp:
            pickle.dump(session, fp)

    @classmethod
    def load_session(cls, file):
        with open(file, 'rb') as fp:
            s = pickle.load(fp)
        return s

    def prompt_pw(self):
        if self.user:
            user = self.user
        else:
            user = input("Username:")
        if self.password:
            password = self.password
        else:
            password = getpass.getpass()
        return {'username': user, 'password': password, 'credentialId': ''}

    def connect(self, r_get=None):
        """
        This is pretty specific to keycloak,
        need to find something less specific for when we will
        use CAF or cilogon
        :return:
        """
        # By default, connect on the welcome page
        if r_get is None:
            r_get = self.s.get(f"{self.root}/")

        params = {}
        decoded_content = r_get.content.decode()
        for k in self.PARAMS:
            params[k] = re.search(f'{k}=(.*?)&', decoded_content).groups()[0]
        post_url = re.search(r'(https://.*?)\?', decoded_content).groups()[0]
        connect = self.s.post(post_url, params=params, data=self.prompt_pw())
        self.save_session(self.session_file, self.s)
        return connect

    def maybe_json(self, data, status=None):
        try:
            loads = json.loads(data)
            if isinstance(loads, dict) and loads.get("DB_ACTION_ERROR"):
                raise refused_error(status)(loads.get("DB_ACTION_ERROR"), status)
            if status is not None and status >= 400:
                # An error status without the API's envelope (e.g. a proxy's JSON) is still a failure, never a success
                raise refused_error(status)(data, status)
            if isinstance(loads, dict):
                if loads.get("DB_ACTION_WARNING"):
                    db_action_warning = loads.get("DB_ACTION_WARNING")
                    if isinstance(db_action_warning, list):
                        db_action_warning = "\n".join(db_action_warning)
                    if self.quiet:
                        logger.warning("WARNINGS written to warning.log")
                        with open('warning.log', 'w') as f:
                            f.write(f"\n{db_action_warning}")
                    else:
                        logger.warning(f"\n{db_action_warning}")
                    loads.pop("DB_ACTION_WARNING")
            self.data_type = 'json'
            return loads
        except json.decoder.JSONDecodeError:
            if isinstance(data, str):
                soup = bs4.BeautifulSoup(data, features="html5lib")
                if soup.get_text().startswith("----------"):
                    # No more printing here otherwise it gets printed twice and without proper parsing
                    pass
                elif soup.get_text().startswith("Welcome"):
                    sys.stdout.write(soup.get_text())
                else:
                    raise refused_error(status)(soup.get_text(), status)
            return data

    @staticmethod
    def refusal(response):
        """The DB_ACTION_ERROR of a refused request, or its text"""
        try:
            error = response.json().get("DB_ACTION_ERROR")
        except (ValueError, AttributeError):
            return response.text
        if not error:
            # JSON without the envelope (e.g. a proxy's {"detail": ...}): its text says more than 'None'
            return response.text
        return "\n".join(error) if isinstance(error, list) else str(error)

    def request(self, method, path, data=None):
        """
        Send the request; while the API answers 503 with Retry-After (another write to the same database is running:
        nothing was done), wait and send it again, for retry_for seconds at most.
        """
        deadline = time.monotonic() + self.retry_for
        attempt = 1
        while True:
            response = self.request_once(method, path, data)
            delay = response.headers.get('Retry-After', '')
            # Only the API's own "database busy" refusal (in its envelope) guarantees nothing was done: retry only it
            if response.status_code != 503 or not delay.isdigit() or "DB_ACTION_ERROR" not in response.text:
                return self.maybe_json(response.text, response.status_code)
            if time.monotonic() + int(delay) > deadline:
                raise BusyError(f"{self.refusal(response)} (Gave up after retrying for {self.retry_for} s: --retry-for.)")
            attempt += 1
            logger.warning(f"Database busy with another write: retrying in {delay} s (attempt {attempt})")
            try:
                time.sleep(int(delay))
            except KeyboardInterrupt:
                sys.stderr.write("\nStopped: nothing was done, the database was busy with another write.\n")
                sys.exit(130)

    def send(self, method, url, **kwargs):
        """
        One HTTP request: the response, or WrongUrlError when no server answers at url (not a traceback). In a
        terminal, says it is still waiting after WAIT_NOTICE seconds. Ctrl-C stops waiting (exit 130), but not the
        API's work: the message says what that means for a read or a write.
        """
        try:
            with waiting_notice():
                return self.s.request(method, url, timeout=(CONNECT_TIMEOUT, None), **kwargs)
        except KeyboardInterrupt:
            sys.stderr.write("\nStopped waiting. " + (STOPPED_READ if method == "GET" else STOPPED_WRITE) + "\n")
            sys.exit(130)
        except requests.exceptions.SSLError:
            reason = "its TLS certificate isn't valid (is it the API?)"
        except requests.exceptions.ConnectTimeout:
            reason = f"no connection within {CONNECT_TIMEOUT} s (wrong address, VPN or firewall?)"
        except requests.exceptions.ConnectionError:
            reason = "the connection failed (no server at this name and port, or the connection was cut)"
            if method != "GET":
                reason += ("; if it was cut after sending, the API may have saved this write: check before sending "
                           "it again")
        except requests.RequestException as error:
            # e.g. an address without http(s)://
            reason = str(error)
        raise WrongUrlError(f"Can't reach the API at {self.root}: {reason}. {URL_HINT}")

    def request_once(self, method, path, data=None):
        """Send the request once, logging in when needed: the response, or an Error."""
        url = f"{self.root}/{path}"
        response = self.send(method, url, data=data, headers=self.token.headers())
        # The API answers its errors in its envelope (400, 409): a bare 404 is a wrong address or path, a bare 405
        # a route that exists but takes another method
        if response.status_code == 405 and "DB_ACTION_ERROR" not in response.text:
            allowed = response.headers.get("Allow", "")
            raise WrongUrlError(f"{method} {url} exists but doesn't accept {method}"
                                + (f" (it takes {allowed})" if allowed else "") + ": use route --method.")
        if response.status_code == 404 and "DB_ACTION_ERROR" not in response.text:
            raise WrongUrlError(
                f"{method} {url} isn't a route of the API (HTTP {response.status_code}): check the path. {URL_HINT}"
            )
        # Behind oauth2-proxy (Keycloak): without the session cookie we get a redirect to the login page
        if self.REDIRECT in response.url:
            self.connect()
            response = self.send(method, url, data=data)
        # The API checks tokens itself (AUTH_MODE 'oidc'): log in when someone is at the terminal
        if response.status_code == 401 and response.headers.get('WWW-Authenticate', '').startswith('Bearer'):
            if not self.token.interactive():
                raise NotLoggedInError(f"{self.refusal(response)} (No terminal here to log in from.)")
            self.token.login()
            response = self.send(method, url, data=data, headers=self.token.headers())
            if response.status_code == 401:
                raise NotLoggedInError(self.refusal(response))
        if response.status_code == 403:
            raise NotAllowedError(self.refusal(response))
        return response

    def get(self, path):
        return self.request('GET', path)

    def post(self, path, data):
        return self.request('POST', path, data=data)


class Pt_Cli(OAuthNego):
    """
    The cli always connect to a specific project, convenience method can be implemented here.
    """
    def __init__(self, project_id, user, password, quiet, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.project_id = project_id
        self.user = user
        self.password = password
        self.quiet = quiet

    def projects(self):
        return self.get("project")

    def vocabulary(self):
        return self.get("vocabulary")

    def help(self):
        return self.get("help")
