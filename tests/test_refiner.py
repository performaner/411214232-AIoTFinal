import hashlib
import io
import tarfile

import pytest
import refiner
from refiner import download

CONTENT = {"model.int8.onnx": b"model" * 1000, "tokens.txt": b"tokens"}


@pytest.fixture
def archive(tmp_path):
    path = tmp_path / "model.tar.bz2"
    with tarfile.open(path, "w:bz2") as tar:
        for name, data in {**CONTENT, "extra.wav": b"skip"}.items():
            info = tarfile.TarInfo(f"folder/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return path.as_uri()


def test_download_extracts_only_needed_files(tmp_path, archive):
    files = {name: hashlib.sha256(data).hexdigest() for name, data in CONTENT.items()}
    progress = []
    download(tmp_path / "out", progress.append, archive, files)
    assert {p.name: p.read_bytes() for p in (tmp_path / "out").iterdir()} == CONTENT
    assert progress[-1] == 1.0


def test_damaged_download_is_rejected(tmp_path, archive):
    with pytest.raises(ValueError):
        download(tmp_path / "out", lambda _: None, archive, {"tokens.txt": "0" * 64})
    assert not list((tmp_path / "out").iterdir())


def test_download_is_retried_until_network_returns(monkeypatch):
    attempts = []

    def flaky(folder, report):
        attempts.append(1)
        if len(attempts) < 3:
            raise OSError("沒有網路")

    monkeypatch.setattr(refiner, "download", flaky)
    monkeypatch.setattr(refiner.time, "sleep", lambda _: None)
    instance = object.__new__(refiner.Refiner)
    instance._download()
    assert len(attempts) == 3
    assert "連不到網路" in instance.message
