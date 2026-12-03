"""Shadow-only model router. Does not grant release authority or change OFC state."""
from dataclasses import dataclass
from threading import Lock
import json, math, re, hashlib
from pathlib import Path

@dataclass(frozen=True)
class Model:
    id: str
    sha256: str
    tier: int
    ram_mib: int
    status: str

def load_registry(path):
    data=json.loads(Path(path).read_text())
    result={}
    for row in data["models"]:
        m=Model(row["id"],row["sha256"],row["tier"],row["ram_mib"],row["status"])
        if m.id in result or not re.fullmatch("[0-9a-f]{64}",m.sha256): raise ValueError("invalid identity")
        if type(m.tier) is not int or not 0<=m.tier<=3 or type(m.ram_mib) is not int or m.ram_mib<=0: raise ValueError("invalid resource")
        result[m.id]=m
    return result

class Budget:
    def __init__(self,ram_mib,calls=3,tokens=1536,wall_sec=360):
        if any(type(x) is not int or x<0 for x in (ram_mib,calls,tokens,wall_sec)): raise ValueError("invalid budget")
        self.ram=ram_mib; self.calls=calls; self.tokens=tokens; self.wall=wall_sec
        self.lock=Lock();self.running=False;self.seen=set()
    def reserve(self,model,execution_id,tokens=512,wall=120):
        with self.lock:
            if not isinstance(execution_id,str) or not execution_id or execution_id in self.seen: return False
            if type(tokens) is not int or type(wall) is not int or tokens<=0 or wall<=0: return False
            if self.running or self.calls<1 or tokens>self.tokens or wall>self.wall or model.ram_mib+1024>self.ram: return False
            self.calls-=1;self.tokens-=tokens;self.wall-=wall;self.running=True;self.seen.add(execution_id)
            return True
    def finish(self):
        with self.lock:
            if not self.running: raise RuntimeError("no reservation")
            self.running=False

def plan(models,budget,difficulty,role,attempted=(),failed=None):
    """Experimental proposals only. Callers must execute under existing fenced scheduler."""
    if role not in ("Ouroboros","Fenrir","Cerberus") or type(difficulty) is not int or not 0<=difficulty<=3: raise ValueError("invalid task")
    if budget.calls<=0 or budget.tokens<512 or budget.wall<120 or budget.running: return None
    choices=[m for m in models.values() if m.status=="CANDIDATE" and m.id not in attempted and m.ram_mib+1024<=budget.ram]
    if failed=="QUALITY": choices=[m for m in choices if m.tier>difficulty]
    if failed in ("RESOURCE","RUNTIME"): choices=[m for m in choices if m.id.startswith("q25-") and m.tier<=difficulty]
    if not choices:return None
    return min(choices,key=lambda m:(abs(m.tier-difficulty),m.ram_mib,m.id)).id

def promotion_decision(*args,**kwargs):
    # No caller-controlled booleans may activate production. Independent signed
    # receipt, operational CAS and explicit approval are not wired in this candidate.
    return {"allowed":False,"reason":"BLOCKED_INDEPENDENT_RECEIPT_AND_USER_APPROVAL","selected_model":None}

def config_digest(config):
    return hashlib.sha256(json.dumps(config,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

class ShadowConfig:
    def __init__(self,config):
        self._value=json.loads(json.dumps(config));self.lock=Lock()
    def read(self):
        with self.lock:return json.loads(json.dumps(self._value))
    def cas(self,expected,replacement):
        with self.lock:
            if config_digest(self._value)!=expected:return False
            if replacement.get("mode")!="SHADOW_ONLY" or replacement.get("production_auto_switch") is not False:return False
            self._value=json.loads(json.dumps(replacement));return True
