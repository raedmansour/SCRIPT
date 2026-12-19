"""Local development entrypoint. No listener is opened on import."""
import argparse
import uvicorn
from .api import create_app


def main():
    parser = argparse.ArgumentParser(description='SCRIPT local backend')
    parser.add_argument('--port',type=int,default=8765)
    args = parser.parse_args()
    uvicorn.run(create_app(),host='127.0.0.1',port=args.port,proxy_headers=False,access_log=False,log_level='warning')


if __name__=='__main__':
    main()
