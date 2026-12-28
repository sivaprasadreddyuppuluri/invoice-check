import io
import tarfile

import pytest

from invoice_check import tools


def test_every_qdrant_build_has_a_full_checksum():
    for file_name, sha256 in tools.QDRANT_BUILDS.values():
        assert file_name.startswith("qdrant-")
        assert len(sha256) == 64


def test_only_the_program_is_unpacked(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "QDRANT_DIR", tmp_path)
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as files:
        for name in (tools.qdrant_command().name, "../outside.txt"):
            info = tarfile.TarInfo(name)
            info.size = 5
            files.addfile(info, io.BytesIO(b"hello"))

    tools._unpack_program(archive.getvalue(), "qdrant.tar.gz")

    assert [path.name for path in tmp_path.iterdir()] == [tools.qdrant_command().name]
    assert not (tmp_path.parent / "outside.txt").exists()


def test_a_download_with_the_wrong_checksum_is_refused(tmp_path, monkeypatch):
    class Response:
        content = b"not qdrant"

        def raise_for_status(self) -> None:
            pass

    monkeypatch.setattr(tools, "QDRANT_DIR", tmp_path / "qdrant")
    monkeypatch.setattr(tools.httpx, "get", lambda *args, **kwargs: Response())
    monkeypatch.setattr(tools.platform, "system", lambda: "Linux")
    monkeypatch.setattr(tools.platform, "machine", lambda: "x86_64")

    with pytest.raises(tools.SetupProblem, match="checksum"):
        tools.install_qdrant()

    assert not tools.qdrant_command().exists()


def test_an_old_node_version_is_explained(monkeypatch):
    class Finished:
        stdout = "v20.1.0\n"

    monkeypatch.setattr(tools.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(tools.subprocess, "run", lambda *args, **kwargs: Finished())

    with pytest.raises(tools.SetupProblem, match=r"v20\.1\.0.*too old.*nodejs\.org"):
        tools.check_node()
