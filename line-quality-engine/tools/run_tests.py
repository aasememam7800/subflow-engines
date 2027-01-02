import contextlib, importlib.util, inspect, io, pathlib, sys, tempfile, traceback
root=pathlib.Path(sys.argv[1]); sys.path.insert(0,str(root))
class Cap:
    def __init__(self): self.buf=io.StringIO(); self.ebuf=io.StringIO()
    def readouterr(self):
        out,err=self.buf.getvalue(),self.ebuf.getvalue()
        self.buf.truncate(0); self.buf.seek(0); self.ebuf.truncate(0); self.ebuf.seek(0)
        return type("R",(),{"out":out,"err":err})()
passed=failed=0; failures=[]
for f in sorted((root/"tests").glob("test_*.py")):
    spec=importlib.util.spec_from_file_location(f.stem,f); mod=importlib.util.module_from_spec(spec)
    try: spec.loader.exec_module(mod)
    except Exception: failures.append((f.name,"import",traceback.format_exc())); continue
    for name in sorted(dir(mod)):
        if not name.startswith("test_"): continue
        fn=getattr(mod,name); params=inspect.signature(fn).parameters
        try:
            with tempfile.TemporaryDirectory() as tmp:
                cap=Cap(); kwargs={}
                if "tmp_path" in params: kwargs["tmp_path"]=pathlib.Path(tmp)
                if "capsys" in params: kwargs["capsys"]=cap
                with contextlib.redirect_stdout(cap.buf), contextlib.redirect_stderr(cap.ebuf): fn(**kwargs)
            passed+=1
        except Exception: failed+=1; failures.append((f.name,name,traceback.format_exc()))
print(f"passed={passed} failed={failed}")
for f,n,tb in failures: print(f,n,"\n",tb[-1000:])
