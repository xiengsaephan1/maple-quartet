"""Cross-platform single instance lock. OS releases lock on process crash."""
import os


class Instance:
    def __init__(self,path):
        self.path=path
        self.file=None

    def __enter__(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.file=open(self.path,"a+b")
        self.file.seek(0)
        if os.name=="nt":
            import msvcrt
            if self.path.stat().st_size==0:
                self.file.write(b"0")
                self.file.flush()
            self.file.seek(0)
            try:
                msvcrt.locking(self.file.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:
                self.file.close()
                raise RuntimeError("Maple Quartet is already running")
        else:
            import fcntl
            try:
                fcntl.flock(self.file,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except OSError:
                self.file.close()
                raise RuntimeError("Maple Quartet is already running")
        return self

    def __exit__(self,*args):
        if os.name=="nt":
            import msvcrt
            self.file.seek(0)
            msvcrt.locking(self.file.fileno(),msvcrt.LK_UNLCK,1)
        self.file.close()
