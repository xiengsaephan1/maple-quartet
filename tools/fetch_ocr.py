"""Fetch the unmodified upstream OCR installer, pinned to its release SHA-256."""
import hashlib
from pathlib import Path
import urllib.request
URL='https://github.com/tesseract-ocr/tesseract/releases/download/5.5.3/tesseract-ocr-w64-setup-5.5.3.20260724.exe'
SHA256='bee9e3434bd94fd65387d9be28cd467a41f61b1275383b55b0f59a1331270ae4'


def main():
    with urllib.request.urlopen(URL,timeout=60) as response:data=response.read(64*1024*1024+1)
    if len(data)>64*1024*1024 or hashlib.sha256(data).hexdigest()!=SHA256:raise ValueError('OCR installer checksum mismatch')
    output=Path(__file__).resolve().parents[1]/'build/dependencies/TesseractSetup.exe';output.parent.mkdir(parents=True,exist_ok=True);output.write_bytes(data)
    print('Verified upstream OCR installer:',SHA256)


if __name__=='__main__':main()
