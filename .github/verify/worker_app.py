"""The real app with YouTube/GitHub pointed at the fake service of concurrency.py."""
import os,sys
sys.path.insert(0,os.getcwd())
import requests
FAKE=os.environ["FAKE"]
from utils import youtube_api,github_api,generation_state as g
youtube_api.API=FAKE+"/yt"; github_api.API=FAKE+"/gh"
if os.environ.get("LEASE"): g.begin.__defaults__=(int(os.environ["LEASE"]),)
from app import app
app.config["RATELIMIT_ENABLED"]=False
if __name__=="__main__": app.run(port=int(sys.argv[1]),threaded=True,use_reloader=False)
