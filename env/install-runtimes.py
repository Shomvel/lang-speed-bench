"""Install the locked Linux x64 distributions before disconnecting the guest."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

LOCK = Path(__file__).with_name("runtimes.lock.json")
PREFIX = Path("/opt/langbench/runtimes")


def install(name, package, archives):
    url = package["url"]
    with tempfile.TemporaryDirectory() as tmp:
        path = (archives or Path(tmp)) / url.rsplit("/", 1)[1]
        if not archives:
            subprocess.run(["curl", "-fsSL", "--retry", "3", "-o", path, url], check=True)
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != package["sha256"]:
                raise ValueError(f"archive digest mismatch for {name}")
        dest = PREFIX / name
        dest.mkdir(parents=True)
        if name == "bun":
            binary = dest / "bin/bun"
            binary.parent.mkdir()
            with zipfile.ZipFile(path) as z, z.open("bun-linux-x64/bun") as src, binary.open("wb") as out:
                shutil.copyfileobj(src, out)
            binary.chmod(0o755)
        else:
            subprocess.run(["tar", "-xf", path, "--strip-components=1", "--no-same-owner", "-C", dest],
                           check=True)
        for rel, digest in package["binaries"].items():
            with (PREFIX / rel).open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                    raise ValueError(f"installed digest mismatch for {rel}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, help="offline directory of the four unmodified archives")
    args = parser.parse_args()
    for name, package in json.loads(LOCK.read_text()).items():
        install(name, package, args.archives)
