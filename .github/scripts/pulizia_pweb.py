#!/usr/bin/env python3
"""Pulizia pWeb scadute (eseguito da .github/workflows/pulizia-pweb.yml, ogni ora).

Una pWeb pubblicata dalla Doxee Platform e' composta da  p/<id>.html  +  cartella p/<id>/ (PDF, FatturaPA, ready.txt).
ready.txt contiene "generated=<epoch secondi>" (scritto dal processo telepass-notify.ipd); per le pWeb piu' vecchie
senza timestamp si usa la data del commit che le ha pubblicate.
Le pWeb con piu' di TTL_HOURS ore vengono tolte con un commit SENZA STORIA (branch sostituito), cosi' spariscono anche
dalla cronologia visibile del repository. Il branch viene sostituito solo se nel frattempo non e' cambiato
(--force-with-lease): se una demo sta pubblicando, si riprova.
"""
import os, re, subprocess, sys, time

TTL = float(os.environ.get("TTL_HOURS", "72")) * 3600
BRANCH = os.environ.get("BRANCH", "main")
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def git(*a, check=True):
    r = subprocess.run(["git", *a], capture_output=True, text=True)
    if check and r.returncode:
        sys.exit(f"git {' '.join(a)} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
    return r


def generated_at(pid):
    try:
        m = re.search(r"generated=(\d{9,})", open(f"p/{pid}/ready.txt", encoding="utf-8").read())
        if m:
            return int(m.group(1))
    except OSError:
        pass
    out = git("log", "-1", "--format=%ct", "--", f"p/{pid}", f"p/{pid}.html", check=False).stdout.strip()
    return int(out) if out else None


def run_once():
    git("fetch", "origin", BRANCH)
    git("checkout", "-B", BRANCH, f"origin/{BRANCH}")
    head = git("rev-parse", "HEAD").stdout.strip()
    ids = set()
    for n in os.listdir("p") if os.path.isdir("p") else []:
        pid = n[:-5] if n.endswith(".html") else n
        if UUID.match(pid):
            ids.add(pid)
    now, expired, stamps = time.time(), [], {}
    for pid in sorted(ids):
        ts = generated_at(pid)
        stamps[pid] = ts
        age = (now - ts) / 3600 if ts else None
        if ts is None or now - ts > TTL:
            expired.append(pid)
        print(f"{pid}  {'?' if age is None else f'{age:6.1f} h'}  {'SCADUTA' if pid in expired else 'ok'}")
    if not expired:
        print("Nessuna pWeb scaduta.")
        return True
    git("checkout", "--orphan", "pulizia")
    for pid in expired:
        git("rm", "-r", "-q", "-f", "--ignore-unmatch", f"p/{pid}", f"p/{pid}.html")
    # le pWeb che restano senza timestamp in ready.txt perderebbero la data del commit (storia azzerata): la scriviamo
    for pid in sorted(ids - set(expired)):
        path = f"p/{pid}/ready.txt"
        try:
            has = re.search(r"generated=\d{9,}", open(path, encoding="utf-8").read())
        except OSError:
            has = None
        if not has and stamps.get(pid):
            os.makedirs(f"p/{pid}", exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"\ngenerated={stamps[pid]}\n")
            git("add", path)
    git("-c", "user.name=pulizia-pweb", "-c", "user.email=pulizia-pweb@users.noreply.github.com",
        "commit", "-q", "-m", f"Pulizia: rimosse {len(expired)} pWeb oltre {TTL / 3600:g} h (storia azzerata)")
    r = git("push", f"--force-with-lease={BRANCH}:{head}", "origin", f"pulizia:{BRANCH}", check=False)
    if r.returncode:
        print("Branch cambiato durante la pulizia (demo in corso?), riprovo.\n" + r.stderr)
        git("checkout", "-f", BRANCH)
        git("branch", "-D", "pulizia")
        return False
    print(f"Rimosse {len(expired)} pWeb; restano {len(ids) - len(expired)}.")
    return True


for attempt in range(5):
    if run_once():
        break
    time.sleep(20)
else:
    sys.exit("Pulizia non riuscita dopo 5 tentativi")
