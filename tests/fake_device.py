"""In-memory controller: real pyzkaccess objects on top of a fake SDK, so tests
check the exact raw values that would go over the wire."""
from pyzkaccess.device import ZK400
from pyzkaccess.device_data.queryset import QuerySet
from pyzkaccess.main import ZKAccess


class FakeSDK:
    is_connected = False

    def __init__(self):
        self.tables = {}       # raw table name -> list of raw rows
        self.params = {"IPAddress": "10.0.0.5"}
        self.unknown_params = set()
        self.written = []      # (table, raw row)
        self.deleted = []
        self.params_written = {}
        self.rt_batches = []   # one list of lines per get_rt_log call

    def get_device_data_count(self, table):
        return len(self.tables.get(table, []))

    def get_device_data(self, table, fields, filters, buffer_size, new_records_only):
        return iter([row for row in self.tables.get(table, [])
                     if all(row.get(k) == v for k, v in filters.items())])

    def _collect(self, table, log):
        while True:
            row = yield
            if row is None:
                return
            log.append((table, dict(row)))

    def set_device_data(self, table):
        return self._collect(table, self.written)

    def delete_device_data(self, table):
        return self._collect(table, self.deleted)

    def get_device_param(self, parameters, buffer_size):
        if self.unknown_params & set(parameters):
            raise ValueError("Parameters returned by a device are differ")
        return {p: self.params.get(p, "0") for p in parameters}

    def set_device_param(self, parameters):
        self.params_written.update(parameters)

    def get_rt_log(self, buffer_size):
        batch = self.rt_batches.pop(0)
        if isinstance(batch, Exception):
            raise batch
        return batch


class FakeZK(ZKAccess):
    def __init__(self, lock_count=4):
        self.sdk = FakeSDK()
        self.sdk.params["LockCount"] = str(lock_count)
        self.device_model = ZK400
        self.queryset_class = QuerySet
        self._event_log = None
