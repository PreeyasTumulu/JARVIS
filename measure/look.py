"""What is in the recordings of "Timers and Such" (CC0), without fetching all 13 GB."""
import collections
import io
import zipfile

from zipls import Far

far = Far("https://zenodo.org/api/records/4623772/files/timers-and-such-v1.0.zip/content")
z = zipfile.ZipFile(io.BufferedReader(far, 1 << 20))
names = z.namelist()
print(f"::notice title=files::{len(names)} files, {far.fetched // 1000} kB read%0A" + "%0A".join(
    f"{n} {folder}" for folder, n in sorted(collections.Counter("/".join(x.split("/")[:2]) for x in names).items())[:40]))
for name in names:
    if name.endswith((".csv", ".md", ".txt", ".json")) and "__MACOSX" not in name:
        head = z.read(name).decode("utf-8", "replace") if z.getinfo(name).file_size < 30_000_000 else ""
        lines = head.splitlines()
        text = "%0A".join(line.replace("%", "%25")[:330] for line in lines[:7])
        print(f"::notice title={name} {z.getinfo(name).file_size} bytes {len(lines)} lines::{text}")
