import argparse

import uvicorn


def main() -> None:
    ap = argparse.ArgumentParser(description="ClipsZone web app")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    print(f"\n  ClipsZone running at http://{a.host}:{a.port}\n")
    uvicorn.run("clipszone.server:app", host=a.host, port=a.port)


if __name__ == "__main__":
    main()
