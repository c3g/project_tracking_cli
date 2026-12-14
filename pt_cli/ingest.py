import argparse
import json
import sys

import shtab

from pt_cli.tools import AddCMD, BadArgumentError, safe_json_loads


def _write_db_action_output(response):
    if not isinstance(response, dict):
        return
    output = response.get("DB_ACTION_OUTPUT", [])
    if isinstance(output, list) and output:
        sys.stdout.write("\n".join([json.dumps(item) for item in output]))


class Ingest:
    """
    Ingest is a subparser of the client in which all ingestion sub-commands are added.
    """

    __tool_name__ = 'ingest'

    def __init__(self, subparser=argparse.ArgumentParser().add_subparsers()):
        self.subparser = subparser.add_parser(self.__tool_name__, help=self.help(), add_help=True).add_subparsers()

    def help(self):
        return (
            f"All {self.__tool_name__} sub commands, those encapsulate all operation pushing "
            f"information into the database. Use 'pt-cli {self.__tool_name__} --help' to see more details."
        )


def register_ingest_commands(subparser, connection_obj):
    ingest_subparser = Ingest(subparser).subparser
    RunProcessing(connection_obj=connection_obj, subparser=ingest_subparser)
    Transfer(connection_obj=connection_obj, subparser=ingest_subparser)
    Analysis(connection_obj=connection_obj, subparser=ingest_subparser)
    DeliveryIngest(connection_obj=connection_obj, subparser=ingest_subparser)


class RunProcessing(AddCMD):
    """
    RunProcessing is a sub-command of Ingest subparser using base AddCMD class
    """
    __tool_name__ = 'run_processing'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.run_processing_input = None

    def help(self):
        return "Will push Run Processing data into the database"

    def arguments(self):
        self.parser.add_argument('--input-json', help="Json file containing all information to add data from Run Processing into the database", type=argparse.FileType('r')).complete = shtab.FILE  # type: ignore[attr-defined]
        self.parser.add_argument('--force', action='store_true', default=False, help="Force ingestion, bypassing certain validation checks")
        self.parser.add_argument('--allow-missing-md5sum', action='store_true', default=False, help="Ingest files without 'file_md5sum' (only for files no longer on disk, e.g. JSON rebuilt for past runs). Without it they are refused, even with --force; a malformed md5sum is always refused. A true 'allow_missing_md5sum' key in the JSON does the same.")

    @property
    def run_processing(self):
        return self.post(f'project/{self.project_id}/ingest_run_processing', data=self.run_processing_input)

    def func(self, parsed_args):
        super().func(parsed_args)
        self.run_processing_input = self.data()
        if not self.run_processing_input and parsed_args.input_json:
            self.run_processing_input = parsed_args.input_json.read()
            file_name = parsed_args.input_json.name
            parsed_args.input_json.close()
            payload = safe_json_loads(self.run_processing_input)
            payload["_source_file"] = file_name
            self.run_processing_input = json.dumps(payload)

        if not self.run_processing_input:
            raise BadArgumentError
        self.project_from_payload(safe_json_loads(self.run_processing_input))

        self.run_processing_input = safe_json_loads(self.run_processing_input)
        # Only when given: a "force" in the JSON stays as sent otherwise
        if parsed_args.force:
            self.run_processing_input["force"] = True
        if parsed_args.allow_missing_md5sum:
            self.run_processing_input["allow_missing_md5sum"] = True
        self.run_processing_input = json.dumps(self.run_processing_input, ensure_ascii=False, indent=4)

        response = self.run_processing
        if isinstance(response, str) and response.startswith("Welcome"):
            pass
        else:
            _write_db_action_output(response)


class Transfer(AddCMD):
    """
    Transfer is a sub-command of Ingest subparser using base AddCMD class
    """
    __tool_name__ = 'transfer'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.transfer_input = None

    def help(self):
        return "Will push a Transfer of data (copy, rsync, mv, etc) into the database"

    def arguments(self):
        self.parser.add_argument('--input-json', help="Json file containing all information to add data from a Transfer into the database", type=argparse.FileType('r')).complete = shtab.FILE  # type: ignore[attr-defined]

    @property
    def transfer(self):
        return self.post(f'project/{self.project_id}/ingest_transfer', data=self.transfer_input)

    def func(self, parsed_args):
        super().func(parsed_args)
        self.transfer_input = self.data()
        if not self.transfer_input and parsed_args.input_json:
            self.transfer_input = parsed_args.input_json.read()
            file_name = parsed_args.input_json.name
            parsed_args.input_json.close()
            payload = safe_json_loads(self.transfer_input)
            payload["_source_file"] = file_name
            self.transfer_input = json.dumps(payload)
        if not self.transfer_input:
            raise BadArgumentError
        self.project_from_payload(safe_json_loads(self.transfer_input))

        response = self.transfer
        if isinstance(response, str) and response.startswith("Welcome"):
            pass
        else:
            _write_db_action_output(response)


class Analysis(AddCMD):
    """
    Analysis is a sub-command of Ingest subparser using base AddCMD class
    """
    __tool_name__ = 'analysis'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.analysis_input = None

    def help(self):
        return "Will push an analysis operation (e.g. a GenPipes run) into the database"

    def arguments(self):
        self.parser.add_argument('--input-json', help="Json file containing all information to add an analysis operation (e.g. a GenPipes run) into the database", type=argparse.FileType('r')).complete = shtab.FILE  # type: ignore[attr-defined]
        self.parser.add_argument('--force', action='store_true', default=False, help="Force ingestion, bypassing certain validation checks")
        self.parser.add_argument('--allow-missing-md5sum', action='store_true', default=False, help="Ingest files without 'file_md5sum' (only for files no longer on disk, e.g. JSON rebuilt for past runs). Without it they are refused, even with --force; a malformed md5sum is always refused. A true 'allow_missing_md5sum' key in the JSON does the same.")

    @property
    def analysis(self):
        return self.post(f'project/{self.project_id}/ingest_analysis', data=self.analysis_input)

    def func(self, parsed_args):
        super().func(parsed_args)
        self.analysis_input = self.data()
        if not self.analysis_input and parsed_args.input_json:
            self.analysis_input = parsed_args.input_json.read()
            file_name = parsed_args.input_json.name
            parsed_args.input_json.close()
            payload = safe_json_loads(self.analysis_input)
            payload["_source_file"] = file_name
            self.analysis_input = json.dumps(payload)
        if not self.analysis_input:
            raise BadArgumentError
        self.project_from_payload(safe_json_loads(self.analysis_input))

        self.analysis_input = safe_json_loads(self.analysis_input)
        # Only when given: a "force" in the JSON stays as sent otherwise
        if parsed_args.force:
            self.analysis_input["force"] = True
        if parsed_args.allow_missing_md5sum:
            self.analysis_input["allow_missing_md5sum"] = True
        self.analysis_input = json.dumps(self.analysis_input, ensure_ascii=False, indent=4)

        response = self.analysis
        if isinstance(response, str) and response.startswith("Welcome"):
            pass
        else:
            _write_db_action_output(response)


class DeliveryIngest(AddCMD):
    """
    DeliveryIngest is a sub-command of Ingest subparser using base AddCMD class
    """
    __tool_name__ = 'delivery'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.delivery_input = None

    def help(self):
        return "Will push a Delivery of data into the database"

    def arguments(self):
        self.parser.add_argument('--input-json', help="Json file containing all information to add data from a Delivery into the database", type=argparse.FileType('r')).complete = shtab.FILE  # type: ignore[attr-defined]
        self.parser.add_argument('--delete', action=argparse.BooleanOptionalAction, default=None, help="Mark the source locations of the delivered files deleted (the default), or keep them with --no-delete. Without either flag, a 'delete' key in the JSON applies.")

    @property
    def delivery(self):
        return self.post(f'project/{self.project_id}/ingest_delivery', data=self.delivery_input)

    def func(self, parsed_args):
        super().func(parsed_args)
        self.delivery_input = self.data()
        if not self.delivery_input and parsed_args.input_json:
            self.delivery_input = parsed_args.input_json.read()
            file_name = parsed_args.input_json.name
            parsed_args.input_json.close()
            payload = safe_json_loads(self.delivery_input)
            payload["_source_file"] = file_name
            self.delivery_input = json.dumps(payload)
        if not self.delivery_input:
            raise BadArgumentError
        self.project_from_payload(safe_json_loads(self.delivery_input))

        self.delivery_input = safe_json_loads(self.delivery_input)
        if parsed_args.delete is not None:
            self.delivery_input["delete"] = parsed_args.delete
        self.delivery_input = json.dumps(self.delivery_input, ensure_ascii=False, indent=4)

        response = self.delivery
        if isinstance(response, str) and response.startswith("Welcome"):
            pass
        else:
            _write_db_action_output(response)
