#!/usr/bin/env python3
import os, re, shutil, subprocess, sys, zipfile, json
import xml.etree.ElementTree as ET
from pathlib import Path

APP = Path(__file__).resolve().parent
SDK = Path("/home/hatch/workspace/proactivity/android-sdk")
BT = SDK / "build-tools/35.0.0"
ANDROID_JAR = SDK / "platforms/android-35/android.jar"
JAVA_HOME = Path("/home/hatch/workspace/proactivity/jdk17")
ENV = dict(os.environ, JAVA_HOME=str(JAVA_HOME), PATH=f"{JAVA_HOME}/bin:{os.environ['PATH']}")
WORK = APP / "build-v29"
DEPS = APP / "build-v18/deps"; POMS = APP / "build-v18/poms"; AAR = APP / "build-v18/aar"  # reuse v1.8 deps
for d in (DEPS, POMS, AAR): d.mkdir(parents=True, exist_ok=True)
REPOS = ["https://dl.google.com/dl/android/maven2", "https://repo.maven.apache.org/maven2"]
NS = {"m": "http://maven.apache.org/POM/4.0.0"}
ROOTS = [("com.google.firebase", "firebase-messaging", "24.1.0"),
         ("androidx.core", "core", "1.15.0")]

def run(cmd):
    print("+", " ".join(str(c) for c in cmd)[:250], flush=True)
    r = subprocess.run([str(c) for c in cmd], env=ENV)
    if r.returncode: sys.exit(r.returncode)

def fetch(g,a,v,ext,dest):
    if dest.exists() and dest.stat().st_size: return True
    for repo in REPOS:
        url=f"{repo}/{g.replace('.','/')}/{a}/{v}/{a}-{v}.{ext}"
        if subprocess.run(["curl","-sL","--fail","-o",str(dest),url]).returncode==0 and dest.exists() and dest.stat().st_size:
            return True
        if dest.exists(): dest.unlink()
    return False

def text(el,tag):
    c=el.find(f"m:{tag}",NS); return c.text.strip() if c is not None and c.text else None

cache={}
def load_pom(g,a,v):
    if (g,a,v) in cache: return cache[(g,a,v)]
    dest=POMS/f"{g}__{a}__{v}.pom"
    if not fetch(g,a,v,"pom",dest): cache[(g,a,v)]=None; return None
    root=ET.parse(dest).getroot()
    props={"project.groupId":g,"project.artifactId":a,"project.version":v,"pom.groupId":g,"pom.version":v}
    mgmt={}
    parent=root.find("m:parent",NS)
    if parent is not None:
        pd=load_pom(text(parent,"groupId"),text(parent,"artifactId"),text(parent,"version"))
        if pd: props.update(pd[0]); mgmt.update(pd[1]); props.update({"project.groupId":g,"project.artifactId":a,"project.version":v})
    pe=root.find("m:properties",NS)
    if pe is not None:
        for ch in pe:
            if ch.text: props[ch.tag.split("}")[-1]]=ch.text.strip()
    def subst(s):
        if s is None: return None
        for _ in range(6):
            m=re.search(r"\$\{([^}]+)\}",s)
            if not m: break
            s=s.replace(m.group(0),props.get(m.group(1),m.group(0)))
        return s
    dm=root.find("m:dependencyManagement/m:dependencies",NS)
    if dm is not None:
        for d in dm.findall("m:dependency",NS):
            mgmt[(subst(text(d,"groupId")),subst(text(d,"artifactId")))]=(subst(text(d,"version")),subst(text(d,"type")) or "jar",subst(text(d,"scope")))
    deps=[]
    de=root.find("m:dependencies",NS)
    if de is not None:
        for d in de.findall("m:dependency",NS):
            g2,a2=subst(text(d,"groupId")),subst(text(d,"artifactId"))
            v2,t2,s2=subst(text(d,"version")),subst(text(d,"type")) or "jar",subst(text(d,"scope")) or "compile"
            if (g2,a2) in mgmt:
                mv,mt,ms=mgmt[(g2,a2)]; v2=v2 or mv; t2=t2 if text(d,"type") else (mt or t2); s2=s2 if text(d,"scope") else (ms or s2)
            opt=text(d,"optional")
            if s2 in ("test","provided","system") or opt=="true": continue
            if v2 and "[" not in v2 and "$" not in v2: deps.append((g2,a2,v2,t2))
    cache[(g,a,v)]=(props,mgmt,deps,subst(text(root,"packaging")) or "jar")
    return cache[(g,a,v)]

def vkey(v):
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r'[.-]',v))
resolved={}
def resolve(g,a,v,typ):
    if g.startswith("android.arch") or g=="com.android.support": return
    key=(g,a)
    if key in resolved and vkey(resolved[key][0])>=vkey(v): return
    resolved[key]=(v,typ)
    pd=load_pom(g,a,v)
    if pd:
        for dg,da,dv,dt in pd[2]: resolve(dg,da,dv,dt)

for g,a,v in ROOTS: resolve(g,a,v,"aar")
print("resolved",len(resolved))
for (g,a),(v,t) in sorted(resolved.items()): print(g,a,v,t)

jars=[]; aar_dirs=[]
for (g,a),(v,t) in sorted(resolved.items()):
    ext = "aar" if t=="aar" else "jar"
    dest=DEPS/f"{a}-{v}.{ext}"
    if not fetch(g,a,v,ext,dest):
        if ext=="aar" and fetch(g,a,v,"jar",DEPS/f"{a}-{v}.jar"): ext="jar"; dest=DEPS/f"{a}-{v}.jar"
        else: print("MISSING",g,a,v,t); continue
    if ext=="aar":
        out=AAR/f"{a}-{v}"
        if not out.exists():
            out.mkdir(parents=True)
            with zipfile.ZipFile(dest) as z: z.extractall(out)
        aar_dirs.append(out)
        if (out/"classes.jar").exists(): jars.append(out/"classes.jar")
        jars += sorted(out.glob("libs/*.jar"))
    else:
        jars.append(dest)

jars=list(dict.fromkeys(jars))
# google-services values
gs=json.load(open(APP/"google-services.json"))
pi=gs["project_info"]; client=gs["client"][0]
vals={
 "google_app_id": client["client_info"]["mobilesdk_app_id"],
 "gcm_defaultSenderId": pi["project_number"],
 "google_api_key": client["api_key"][0]["current_key"],
 "google_crash_reporting_api_key": client["api_key"][0]["current_key"],
 "google_storage_bucket": pi.get("storage_bucket",""),
 "project_id": pi["project_id"],
}
res_gs=WORK/"res-google"; 
if res_gs.exists(): shutil.rmtree(res_gs)
(res_gs/"values").mkdir(parents=True)
xml='<?xml version="1.0" encoding="utf-8"?>\n<resources>\n' + "".join(
 f'  <string name="{k}" translatable="false">{v}</string>\n' for k,v in vals.items() if v) + "</resources>\n"
(res_gs/"values/google_services.xml").write_text(xml)

# merge manifests: collect application children + permissions from AARs
ANDROID="{http://schemas.android.com/apk/res/android}"
app_manifest=ET.parse(APP/"AndroidManifest.xml")
app_root=app_manifest.getroot()
app_root.set(ANDROID+"versionCode","20"); app_root.set(ANDROID+"versionName","2.9")
app_el=app_root.find("application")
existing={ (el.tag, el.get(ANDROID+"name")) for el in app_el }
perms={el.get(ANDROID+"name") for el in app_root.findall("uses-permission")}
for d in aar_dirs:
    mf=d/"AndroidManifest.xml"
    if not mf.exists(): continue
    try: r=ET.parse(mf).getroot()
    except Exception as e: print("manifest parse fail",d,e); continue
    for el in r.findall("uses-permission"):
        n=el.get(ANDROID+"name")
        if n and n not in perms and "${" not in n:
            perms.add(n); app_root.insert(2, el)
    lib_app=r.find("application")
    if lib_app is None: continue
    for el in list(lib_app):
        n=el.get(ANDROID+"name") or ""
        for k,v in list(el.attrib.items()):
            if "${applicationId}" in v: el.set(k, v.replace("${applicationId}","ua.ihor.kvartira34app"))
        if "${" in ET.tostring(el,encoding="unicode"): continue
        if (el.tag,n) in existing:
            # ВАЖЛИВО: не губити дочірні meta-data/intent-filter дублів.
            # ComponentDiscoveryService є в кількох AAR, кожен зі своїм
            # реєстратором (Messaging, Installations, Transport...);
            # простий skip лишав тільки перший і FCM не працював.
            target = next(e for e in app_el
                          if e.tag == el.tag and e.get(ANDROID+"name") == n)
            have = {(c.tag, c.get(ANDROID+"name"),
                     ET.tostring(c,encoding="unicode")) for c in target}
            for child in list(el):
                key = (child.tag, child.get(ANDROID+"name"),
                       ET.tostring(child,encoding="unicode"))
                if key not in have:
                    target.append(child); have.add(key)
            continue
        existing.add((el.tag,n)); app_el.append(el)
ET.register_namespace("android","http://schemas.android.com/apk/res/android")
merged=WORK/"AndroidManifest.xml"
app_manifest.write(merged,encoding="utf-8",xml_declaration=True)
print("merged manifest children",len(list(app_el)),"perms",sorted(perms))
_merged_text = merged.read_text()
for _reg in ("FirebaseMessagingRegistrar","FirebaseInstallationsRegistrar",
             "TransportRegistrar","FirebaseInitProvider"):
    assert _reg in _merged_text, f"missing {_reg} in merged manifest"
print("registrars OK")
assert "androidx.core.content.FileProvider" in _merged_text, "missing FileProvider"
assert "ua.ihor.kvartira34app.fileprovider" in _merged_text, "missing fileprovider authority"
assert (APP/"res/xml/file_paths.xml").exists(), "missing res/xml/file_paths.xml"
assert "ACTION_IMAGE_CAPTURE" in (APP/"src/ua/ihor/kvartira34app/MainActivity.java").read_text(), "missing camera intent"
assert "kvartira34_events_novib2" in (APP/"src/ua/ihor/kvartira34app/MainActivity.java").read_text(), "missing novib channel MainActivity"
assert "kvartira34_events_novib2" in (APP/"src/ua/ihor/kvartira34app/KvartiraMessagingService.java").read_text(), "missing novib channel service"
assert "enableVibration(true)" not in (APP/"src/ua/ihor/kvartira34app/MainActivity.java").read_text()+(APP/"src/ua/ihor/kvartira34app/KvartiraMessagingService.java").read_text(), "vibration still enabled"
assert "kvartira34_events_novib2" in (APP/"AndroidManifest.xml").read_text(), "missing novib channel in AndroidManifest"
assert '"kvartira34_events"' not in (APP/"AndroidManifest.xml").read_text(), "old channel still in AndroidManifest"
assert "android.permission.VIBRATE" not in _merged_text, "VIBRATE permission still in merged manifest"
assert "android.permission.VIBRATE" not in (APP/"AndroidManifest.xml").read_text(), "VIBRATE permission still in AndroidManifest"
_src=(APP/"src/ua/ihor/kvartira34app/MainActivity.java").read_text()+(APP/"src/ua/ihor/kvartira34app/KvartiraMessagingService.java").read_text()
assert "DEFAULT_VIBRATE" not in _src and "setVibrationPattern" not in _src, "vibration pattern/default still in sources"
assert _src.count("enableVibration(false)")==2, "channel vibration must be explicitly disabled"
print("no-vibration OK")
print("manifest channel OK")
print("camera shell OK")

# resources
res_dirs=[("app",APP/"res"),("google",res_gs)]
for d in aar_dirs:
    if (d/"res").is_dir() and any((d/"res").rglob("*")): res_dirs.append((d.name,d/"res"))
compiled=WORK/"compiled"
if compiled.exists(): shutil.rmtree(compiled)
compiled.mkdir(); flats=[]
for name,res in res_dirs:
    out=compiled/name; out.mkdir()
    run([BT/"aapt2","compile","--dir",res,"-o",out])
    flats+=sorted(out.glob("*.flat"))
pkgs=set()
for d in aar_dirs:
    mf=d/"AndroidManifest.xml"
    if mf.exists():
        m=re.search(r'package="([^"]+)"',mf.read_text(errors="ignore"))
        if m: pkgs.add(m.group(1))
gen=WORK/"gen"
if gen.exists(): shutil.rmtree(gen)
gen.mkdir()
run([BT/"aapt2","link","--manifest",merged,"-I",ANDROID_JAR,"--java",gen,
     "--extra-packages",":".join(sorted(pkgs)),"--min-sdk-version","23","--target-sdk-version","35",
     "--version-code","20","--version-name","2.9","--auto-add-overlay",
     "-o",WORK/"resources.apk"]+flats)

sources=list(gen.rglob("*.java"))+list((APP/"src").rglob("*.java"))
classes=WORK/"classes"
if classes.exists(): shutil.rmtree(classes)
classes.mkdir()
src_list=WORK/"sources.txt"; src_list.write_text("\n".join(str(s) for s in sources))
cp=":".join([str(ANDROID_JAR)]+[str(j) for j in jars])
run([JAVA_HOME/"bin/javac","-source","17","-target","17","-encoding","UTF-8","-nowarn","-cp",cp,"-d",classes,f"@{src_list}"])
app_jar=WORK/"app-classes.jar"
with zipfile.ZipFile(app_jar,"w",zipfile.ZIP_DEFLATED) as z:
    for f in sorted(classes.rglob("*.class")): z.write(f,f.relative_to(classes))
dex=WORK/"dex"
if dex.exists(): shutil.rmtree(dex)
dex.mkdir()
run([BT/"d8","--min-api","23","--lib",ANDROID_JAR,"--output",dex,app_jar]+jars)
dexes=sorted(dex.glob("*.dex")); print("dex",[(d.name,d.stat().st_size) for d in dexes])

# assets: current HTML with APP_VERSION_CODE=20
html=(APP.parent.parent/"kvartira34-github/index.html").read_text()
html2=re.sub(r"var APP_VERSION_CODE = \d+;","var APP_VERSION_CODE = 20;",html,count=1)
assert "var APP_VERSION_CODE = 20;" in html2
unsigned=WORK/"unsigned.apk"
with zipfile.ZipFile(WORK/"resources.apk") as zin, zipfile.ZipFile(unsigned,"w",zipfile.ZIP_DEFLATED) as zout:
    names=set()
    for item in zin.infolist():
        names.add(item.filename)
        zout.writestr(item.filename,zin.read(item.filename),
            compress_type=zipfile.ZIP_STORED if item.filename=="resources.arsc" else zipfile.ZIP_DEFLATED)
    zout.writestr("assets/public/index.html",html2)
    # native libs from AARs
    for d in aar_dirs:
        for so in sorted(d.glob("jni/**/*.so")):
            arc="lib/"+str(so.relative_to(d/"jni"))
            if arc not in names: zout.write(so,arc); names.add(arc)
    for d in dexes: zout.write(d,d.name)
aligned=WORK/"aligned.apk"
run([BT/"zipalign","-f","-p","4",unsigned,aligned])
ks=APP.parent/"kvartira34-apk-build/manual/debug.keystore"
final=APP/"kvartira34-app-v2.9-debug.apk"
run([BT/"apksigner","sign","--ks",ks,"--ks-pass","pass:android","--key-pass","pass:android","--out",final,aligned])
print("SIGNED",final,final.stat().st_size)
