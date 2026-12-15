"""
Listings longer than a page (API 4.0.0): the API refuses a listing of more than 50000 rows sent without 'limit'.
pt-cli then asks for it page by page with 'limit' and 'after_id' and writes the pages as one reply, one page in
memory at a time.
"""
import json
import sys
import urllib.parse

PAGE_SIZE = 50000
# get_unless_paged's answer when the API refused the listing as longer than a page
PAGED = object()


class _LongerThanAPage(Exception):
    pass


def needs_pages(text, status):
    """The API's answer refuses a listing because it is longer than a page (page_response in the API)."""
    return status == 400 and '"DB_ACTION_ERROR"' in text and "More than " in text and "next_after_id" in text


def get_unless_paged(session, url):
    """
    session.get(url), or PAGED when the API refuses it as longer than a page. pt-cli's errors print and exit as
    they are made, so the refusal is caught in maybe_json, before it becomes one.
    """
    def check(data, status=None):
        if needs_pages(data, status):
            raise _LongerThanAPage
        return type(session).maybe_json(session, data, status)
    session.maybe_json = check
    try:
        return session.get(url)
    except _LongerThanAPage:
        return PAGED
    finally:
        del session.maybe_json


def split(url):
    """
    (path, json filters) of a GET url whose query is empty or a single json= parameter without 'limit' or
    'after_id', else None: such a url is sent as it is.
    """
    path, _, query = url.partition('?')
    if not query:
        return path, {}
    if not query.startswith('json='):
        return None
    raw = query[len('json='):]
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        try:
            data = json.loads(urllib.parse.unquote(raw))
        except json.JSONDecodeError:
            return None
    if not isinstance(data, dict) or 'limit' in data or 'after_id' in data:
        return None
    return path, data


def pages(get, path, data, limit=PAGE_SIZE):
    """Each page's reply of GET path for the json filters data, following next_after_id until it is null."""
    after_id = None
    while True:
        query = {**data, 'limit': limit}
        if after_id is not None:
            query['after_id'] = after_id
        reply = get(f"{path}?json={urllib.parse.quote(json.dumps(query))}")
        yield reply
        after_id = reply.get('next_after_id')
        if after_id is None:
            return


def write(out, replies):
    """
    Write the pages' rows as one {"DB_ACTION_OUTPUT": [...], "next_after_id": null}, the shape of a one-page reply,
    as each page arrives. A failure after the first page leaves unfinished JSON, which jq or json.loads refuse.
    Ctrl-C stops before the next page (exit 130): the API only finishes the page it is working on.
    """
    out.write('{"DB_ACTION_OUTPUT": [')
    written = 0
    try:
        for reply in replies:
            for row in reply['DB_ACTION_OUTPUT']:
                out.write(('' if written == 0 else ', ') + json.dumps(row))
                written += 1
            out.flush()
    except KeyboardInterrupt:
        # Ctrl-C between two requests
        sys.stderr.write(f"\nInterrupted after {written} rows: the output is incomplete.\n")
        sys.exit(130)
    except SystemExit as stop:
        # Ctrl-C while waiting for a page: connect.send said why and exits
        if stop.code == 130:
            sys.stderr.write(f"{written} rows written: the output is incomplete.\n")
        raise
    out.write('], "next_after_id": null}')
