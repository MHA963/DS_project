import os
import tempfile
import zlib

from client import Client
from cluster import Cluster
from common import ZLEVEL


def test_zip_round_trip():
    data = b"Repeated test content. " * 10_000
    expected_blob = zlib.compress(data, ZLEVEL)

    # Keep the cluster data after stopping its processes; Windows may still have
    # the SQLite file handle open when TemporaryDirectory tries to remove it.
    cluster_root = os.path.join(tempfile.gettempdir(), "mp_zip_test")
    with Cluster(6, cluster_root, codec="zip"):
        client = Client()

        stored = client.store("compressed.txt", data)
        assert stored.status_code == 201, stored.text
        stored_meta = stored.json()

        assert stored_meta["codec"] == "zip"
        assert stored_meta["size"] == len(data)
        assert stored_meta["stored_size"] == len(expected_blob)
        assert stored_meta["stored_size"] < stored_meta["size"]

        # Check the value persisted in the lead's metadata, not just the PUT response.
        info = client.s.get(f"{client.base}/files/compressed.txt/info")
        assert info.status_code == 200, info.text
        info_meta = info.json()
        assert info_meta["stored_size"] == len(expected_blob)
        assert info_meta["codec"] == "zip"

        retrieved = client.retrieve("compressed.txt")
        assert retrieved.status_code == 200, retrieved.text
        assert retrieved.headers["X-Codec"] == "zip"
        assert retrieved.content == data


if __name__ == "__main__":
    test_zip_round_trip()
    print("PASS ZIP store, size metadata, and byte-exact retrieve")