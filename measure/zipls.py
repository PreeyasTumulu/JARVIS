"""The list of files in a zip on a server, without fetching the zip (only its last part)."""
import io, sys, urllib.request, zipfile, collections, re
class Far(io.RawIOBase):
    def __init__(self, url):
        self.url, self.at = url, 0
        r = urllib.request.urlopen(urllib.request.Request(url, method="HEAD", headers={"User-Agent": "dataset-check"}), timeout=60)
        self.size = int(r.headers["Content-Length"]); self.url = r.geturl(); self.fetched = 0
    def seekable(self): return True
    def readable(self): return True
    def seek(self, n, whence=0):
        self.at = n if whence == 0 else self.at + n if whence == 1 else self.size + n
        return self.at
    def tell(self): return self.at
    def readinto(self, b):
        if self.at >= self.size: return 0
        end = min(self.size, self.at + len(b)) - 1
        q = urllib.request.Request(self.url, headers={"Range": f"bytes={self.at}-{end}", "User-Agent": "dataset-check"})
        data = urllib.request.urlopen(q, timeout=90).read(); b[:len(data)] = data; self.at += len(data); self.fetched += len(data)
        return len(data)
if __name__ == "__main__":
    far = Far(sys.argv[1]); z = zipfile.ZipFile(io.BufferedReader(far, 1 << 20)); n = z.namelist()
    print(len(n), "files;", far.fetched // 1000, "kB read")
    c = collections.Counter("/".join(x.split("/")[:-1]) for x in n)
    for k, v in sorted(c.items())[:60]: print(v, k)
    print([x for x in n if x.endswith((".csv", ".md", ".txt", ".json"))][:20])
