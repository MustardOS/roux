import os
import sys
import zipfile

path = sys.argv[1]
if zipfile.is_zipfile(path):
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(path + ".new", "w") as target:
        for entry in source.infolist():
            data = source.read(entry)
            entry.compress_type = zipfile.ZIP_STORED
            target.writestr(entry, data)
    os.replace(path + ".new", path)
