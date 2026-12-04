import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from .store import home


def main():
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    import argparse
    parser=argparse.ArgumentParser(description="공시연구소 로컬 서비스")
    parser.add_argument("--port",type=int,default=8873)
    parser.add_argument("--open",action="store_true")
    args=parser.parse_args()
    url=f"http://127.0.0.1:{args.port}/"
    home().mkdir(parents=True,exist_ok=True)
    lock=(home()/"server.lock").open("a+b")
    try:
        if os.name=="nt":
            import msvcrt
            lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        print("같은 원장을 사용하는 서비스가 이미 실행 중입니다.")
        if args.open:
            webbrowser.open(url)
        return
    def open_ready():
        for _ in range(120):
            try:
                with urllib.request.urlopen(url+"v1/status",timeout=1) as response:
                    if response.status==200:
                        webbrowser.open(url)
                        return
            except OSError:
                time.sleep(.5)
    if args.open:
        threading.Thread(target=open_ready,daemon=True).start()
    print("공시연구소 "+url,flush=True)
    try:
        uvicorn.run("service.app:app",host="127.0.0.1",port=args.port,log_level="info")
    finally:
        lock.close()


if __name__=="__main__":
    main()

