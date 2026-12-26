"""Four real server processes (gunicorn) sharing one database, with a local fake Gemini/YouTube
that counts calls. Run from backend/ with DATABASE_URL set to a throw-away database.
No real service is called; the accounts and passwords below exist only in that database."""
import os,sys,json,time,re,threading,subprocess,collections,http.server,random,platform
from concurrent.futures import ThreadPoolExecutor
HERE=os.path.dirname(os.path.abspath(__file__)); FP=5990; FAKE=f"http://127.0.0.1:{FP}"
calls=[]; MODE=["ok"]; DELAY=[1.5]; L=threading.Lock(); STARTED=threading.Event()
class H(http.server.BaseHTTPRequestHandler):
    def do(self):
        body=self.rfile.read(int(self.headers.get("content-length") or 0)).decode("utf-8","replace"); kind="yt" if self.path.startswith("/yt/search") else "ytv" if self.path.startswith("/yt") else "gem"
        with L: calls.append((kind,self.path.split("?")[0].split("/")[-1]))
        STARTED.set(); time.sleep(DELAY[0])
        if kind=="gem":
            if MODE[0]=="429": return self.out(429,{"error":{"code":429,"message":"quota PerDay","status":"RESOURCE_EXHAUSTED","details":[{"quotaId":"GenerateRequestsPerDayPerProject"}]}})
            r=random.randrange(10**9)
            if "multiple-choice" in body: d=[{"question":f"{w} scenario {r} number {i}: which {w} {v} approach fits case {i*7}?","option_a":"alpha","option_b":"beta","option_c":"gamma","option_d":"delta","correct_answer":"ABCD"[i%4],"difficulty":["Easy","Medium","Hard"][i%3]} for i,(w,v) in enumerate(zip("lexer parser macro module record tuple stream buffer socket thread".split(),"red blue green cyan pink gold teal lime navy rust".split()))]
            else: d=[{"day_number":i+1,"topic":f"Plan {r} step {i+1}","description":"Practise it.","resource_hint":"YouTube: step","duration_hours":1.5} for i in range(8)]
            return self.out(200,{"candidates":[{"content":{"role":"model","parts":[{"text":json.dumps(d)}]},"finishReason":"STOP"}]})
        if kind=="yt": return self.out(200,{"items":[{"id":{"videoId":"abcdefghij%d"%i}} for i in range(4)]})
        return self.out(200,{"items":[]})
    def out(self,c,b):
        d=json.dumps(b).encode()
        try: self.send_response(c); self.send_header("content-type","application/json"); self.send_header("content-length",str(len(d))); self.end_headers(); self.wfile.write(d)
        except OSError: pass
    do_GET=do_POST=do
    def log_message(self,*a): pass
class T(http.server.ThreadingHTTPServer): request_queue_size=128; daemon_threads=True
threading.Thread(target=T(("127.0.0.1",FP),H).serve_forever,daemon=True).start()
os.environ.update(FAKE=FAKE,GOOGLE_GEMINI_BASE_URL=FAKE,GEMINI_API_KEY="fake",YOUTUBE_API_KEY="fake",LEARNING_RESOURCES_ENABLED="1",YOUTUBE_DAILY_SEARCHES="6",LEASE="6",JOB_PROVIDERS="",FL_GLOBAL_MODEL_PATH=HERE+"/fl.npz",MARKET_DEMAND_PATH=HERE+"/md.json",PYTHONPATH=HERE)
sys.path[:0]=[os.getcwd(),HERE]
from worker_app import app
from extensions import db
from models import *
import requests
N=8; ports=[5061,5062,5063,5064]
with app.app_context():
    db.create_all()
    from werkzeug.security import generate_password_hash as gh
    ids=[]
    for i in range(N):
        s=Student(name=f"S{i}",email=f"s{i}@t.com",password_hash=gh("password123",method="pbkdf2:sha256:1000"),college="C",course="B"); db.session.add(s); db.session.flush(); ids.append(s.id)
    db.session.commit()
def skill(name):
    out=[]
    with app.app_context():
        for i in ids:
            k=Skill(student_id=i,skill_name=name); db.session.add(k); db.session.flush(); out.append(k.id)
        db.session.commit()
    return out
logf=open(HERE+"/workers.log","w"); W={}
def start(p):
    cmd=[sys.executable,HERE+"/worker_app.py",str(p)] if platform.system()=="Windows" else [os.path.join(os.path.dirname(sys.executable),"gunicorn"),"worker_app:app","-b",f"127.0.0.1:{p}","--workers","1","--threads","8","--timeout","120"]
    W[p]=subprocess.Popen(cmd,stdout=logf,stderr=logf,start_new_session=platform.system()!="Windows")
def kill(p):
    if platform.system()=="Windows": W[p].kill()
    else: import signal; os.killpg(W[p].pid,signal.SIGKILL)
    W[p].wait()
fails=0; LINES=[]
def check(n,ok,info=""):
    global fails; fails+=not ok; LINES.append(f"{'PASS' if ok else 'FAIL'} {n} | {info}"); print(LINES[-1],flush=True)
def burst(jobs):
    b=threading.Barrier(len(jobs))
    def run(j): b.wait(); t=time.time(); r=j(); return r,time.time()-t
    with ThreadPoolExecutor(len(jobs)) as e: return [f.result() for f in [e.submit(run,j) for j in jobs]]
def n(kind): return sum(c[0]==kind for c in calls)
try:
    for p in ports: start(p)
    for p in ports:
        for _ in range(240):
            try: requests.get(f"http://127.0.0.1:{p}/api/health",timeout=2); break
            except requests.RequestException: time.sleep(.25)
    ss=[]
    for i in range(N):
        s=requests.Session(); assert s.post(f"http://127.0.0.1:5061/api/auth/login",json={"email":f"s{i}@t.com","password":"password123"}).ok; ss.append(s)
    U=lambda k: f"http://127.0.0.1:{ports[k%4]}/api/student"
    get=lambda i,k,path: lambda: ss[i].get(U(k)+path,timeout=90); post=lambda i,k,path,j: lambda: ss[i].post(U(k)+path,json=j,timeout=90)
    def q(fn):
        with app.app_context(): r=fn(); db.session.remove(); return r
    # A quiz
    k=skill("zigquiz"); calls.clear(); r=burst([get(i%N,i,f"/get_quiz/{k[i%N]}") for i in range(32)])
    bank=q(lambda:[x.question for x in QuestionBank.query.filter_by(skill_name="zigquiz")])
    check("32 simultaneous quiz opens, 8 students, 4 workers: one Gemini call",n("gem")==1 and all(x.status_code==200 for x,_ in r) and len(bank)==len(set(bank))==10,f"calls={n('gem')} statuses={collections.Counter(x.status_code for x,_ in r)} bank={len(bank)} slowest={max(t for _,t in r):.1f}s")
    quiz=r[0][0].json()["questions"]; calls.clear(); r=burst([get(i%N,i+1,f"/get_quiz/{k[i%N]}") for i in range(32)])
    check("opened again: served from the database",n("gem")==0 and all(x.ok for x,_ in r),f"calls={n('gem')} slowest={max(t for _,t in r):.1f}s")
    # B submit same quiz twice at once on two workers
    a={str(x["id"]):"A" for x in quiz}; r=burst([post(0,i,f"/submit_quiz/{k[0]}",{"answers":a}) for i in range(4)])
    h=q(lambda:[(x.student_id,x.question_id) for x in QuizQuestionHistory.query]); v=q(lambda:SkillVerification.query.filter_by(skill_id=k[0]).count())
    check("same quiz submitted 4x at once: no error, no duplicate history",all(x.ok for x,_ in r) and len(h)==len(set(h))==len(quiz),f"statuses={[x.status_code for x,_ in r]} history={len(h)} attempts stored={v}")
    # C roadmap
    calls.clear(); r=burst([post(i,i,"/roadmap/skills",{"skill_name":"zigroad"}) for i in range(N)])
    rows=q(lambda:[(x.student_id,x.day_number,x.topic) for x in StudyPlan.query.filter_by(skill_name="zigroad")]); per=collections.Counter(x[0] for x in rows)
    check("8 students add the same new skill: one Gemini call, one plan each",n("gem")==1 and all(x.status_code==201 for x,_ in r) and len(rows)==len(set(rows)) and len(set(per.values()))==1 and len(per)==N,f"calls={n('gem')} days each={set(per.values())} statuses={collections.Counter(x.status_code for x,_ in r)}")
    dup=[]
    for t in range(5):
        name=f"zigdouble{t%2}"
        i=t+1; r=burst([post(i,j,"/roadmap/skills",{"skill_name":name}) for j in range(4)])
        d=q(lambda:[x.day_number for x in StudyPlan.query.filter_by(student_id=ids[i],skill_name=name)]); g=q(lambda:SkillGap.query.filter_by(student_id=ids[i],missing_skill=name).count()); dup.append((len(d),len(set(d)),g,[x.status_code for x,_ in r]))
    check("one student sends the same add 4x at once: no duplicate days",all(a==b and g==1 for a,b,g,_ in dup),f"(rows, distinct days, gaps, statuses)={dup}")
    # regenerate simultaneously with a completed day
    pid=q(lambda:StudyPlan.query.filter_by(student_id=ids[0],skill_name="zigroad",day_number=2).first().id); assert ss[0].post(U(0)+f"/complete_roadmap_day/{pid}",json={}).ok
    q(lambda:(setattr(db.session.get(Student,ids[0]),"target_career","data analyst"),db.session.commit()))
    MODE[0]="429"; DELAY[0]=.2; calls.clear(); r=burst([post(0,j,"/generate_roadmap",{}) for j in range(4)])
    st=q(lambda:[(x.skill_name,x.day_number) for x in StudyPlan.query.filter_by(student_id=ids[0])]); done=q(lambda:[(x.id,x.is_completed) for x in StudyPlan.query.filter_by(student_id=ids[0],is_completed=True)])
    check("regenerate clicked 4x at once: completed day kept, no duplicates",done==[(pid,True)] and len(st)==len(set(st)) and all(x.ok for x,_ in r),f"done={done} rows={len(st)} distinct={len(set(st))} statuses={[x.status_code for x,_ in r]} Gemini calls={n('gem')}")
    MODE[0]="ok"
    for path in ("/generate_roadmap","/analyze_skill_gap"):
        q(lambda:(setattr(db.session.get(Student,ids[7]),"target_career","data scientist"),SkillGap.query.filter_by(student_id=ids[7]).delete(),StudyPlan.query.filter_by(student_id=ids[7]).delete(),db.session.commit()))
        r=burst([post(7,j,path,{}) for j in range(8)])
        gp=q(lambda:[x.missing_skill for x in SkillGap.query.filter_by(student_id=ids[7])]); dy=q(lambda:[(x.skill_name,x.day_number) for x in StudyPlan.query.filter_by(student_id=ids[7])])
        check(f"first {path} sent 8x at once: nothing stored twice",all(x.ok for x,_ in r) and gp and len(gp)==len(set(gp)) and len(dy)==len(set(dy)),f"gaps={len(gp)} days={len(dy)} statuses={collections.Counter(x.status_code for x,_ in r)}")
    # D quota exhausted
    MODE[0]="429"; k2=skill("zigquota"); k3=skill("zigquotb"); calls.clear(); r=burst([get(i%N,i,f"/get_quiz/{k2[i%N]}") for i in range(32)]); c1=n("gem")
    r2=burst([get(i%N,i+1,f"/get_quiz/{k2[i%N]}") for i in range(32)]); c2=n("gem")-c1
    for _ in range(3): burst([get(i,j,f"/get_quiz/{k3[i]}") for i in range(4) for j in range(4)])
    st=q(lambda:db.session.get(ContentGenerationState,"quiz:zigquota").failure_count)
    check("quota used up: 64 clicks make at most 4 calls (one per model), then cool-down",c1<=4 and c2==0 and st==1 and all(x.status_code==503 and x.json()["retry_after_seconds"]>0 for x,_ in r+r2),f"first burst={c1} second burst={c2} other skill after that={n('gem')-c1-c2} failures recorded={st}")
    q(lambda:(ContentGenerationState.query.update({"next_attempt_at":None}),db.session.commit()))
    # E YouTube
    DELAY[0]=1.0; day=q(lambda:[x.id for i in ids[:7] for x in StudyPlan.query.filter_by(student_id=i,skill_name="zigroad",day_number=3)]); calls.clear()
    r=burst([get(i%7,i,f"/roadmap/days/{day[i%7]}/videos") for i in range(24)])
    check("24 simultaneous video lookups of one topic: one search",n("yt")==1 and all(x.ok for x,_ in r),f"searches={n('yt')}")
    DELAY[0]=.3; plans=q(lambda:[(x.student_id,x.id) for x in StudyPlan.query.filter(StudyPlan.skill_name.in_(["zigdouble0","zigdouble1"]))]); calls.clear()
    r=burst([get(ids.index(s),i,f"/roadmap/days/{p}/videos") for i,(s,p) in enumerate(plans)]); used=q(lambda:[(x.provider,x.calls) for x in ApiUsage.query])
    check("daily search budget (6) is never exceeded across workers",n("yt")<=5 and used==[("youtube",6)] and all(x.ok for x,_ in r),f"requests={len(plans)} new searches={n('yt')} counter={used}")
    # F crash: fresh workers (their breaker memory is empty), kill the one generating
    for p in ports: kill(p)
    MODE[0]="ok"; DELAY[0]=4
    for p in ports: start(p)
    for p in ports:
        for _ in range(240):
            try: requests.get(f"http://127.0.0.1:{p}/api/health",timeout=2); break
            except requests.RequestException: time.sleep(.25)
    k4=skill("zigcrash"); calls.clear(); STARTED.clear()
    def victim():
        try: ss[0].get(U(0)+f"/get_quiz/{k4[0]}",timeout=30)
        except requests.RequestException as e: print('victim:',type(e).__name__,round(time.time()-t0,1),'s')
    t0=time.time(); th=threading.Thread(target=victim); th.start(); assert STARTED.wait(60); print('call started after',round(time.time()-t0,1),'s'); kill(ports[0]); th.join(); DELAY[0]=.5; t=time.time()
    ok=None
    while time.time()-t<25:
        x=ss[1].get(U(1)+f"/get_quiz/{k4[1]}",timeout=40)
        if x.ok: ok=time.time()-t; break
        time.sleep(.5)
    check("worker killed while generating: another takes over after the lease (6 s here, 90 s real)",ok is not None and n("gem")==2,f"recovered after {ok and round(ok,1)} s, calls={n('gem')}")
finally:
    for p in W:
        try: kill(p)
        except Exception: pass
    logf.close(); t=open(HERE+"/workers.log",errors="replace").read(); print("tracebacks in worker logs:",t.count("Traceback"),"| HTTP 500:",len(re.findall(r'" 500 ',t)),"| locked:",t.count("database is locked"))
bad=len(re.findall(r'" 500 ',t)) or t.count("Traceback")
if bad: print(t[-6000:])
ok=not fails and not bad and len(LINES)==12
print(f"::{'notice' if ok else 'error'} title=Four-process concurrency::"+"%0A".join([f"{sum(x[:4]=='PASS' for x in LINES)} of 12 passed"]+LINES),flush=True); os._exit(not ok)
