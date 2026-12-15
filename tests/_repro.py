import os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
API = os.path.join(KIT, "api", "cxc-checker-captcha-integrated.py")
env = dict(os.environ)
env.update({"API_KEY": "k", "ADMIN_PASSWORD": "p", "SECRET_KEY": "s", "PYTHONUNBUFFERED": "1"})
code = (
    "import importlib.util, sys\n"
    "spec = importlib.util.spec_from_file_location('m', %r)\n"
    "m = importlib.util.module_from_spec(spec)\n"
    "sys.modules['m'] = m\n"
    "spec.loader.exec_module(m)\n"
    "print('RETRIES:' + str(m.MAX_CAPTCHA_RETRIES))\n"
) % API
p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120)
print("RC:", p.returncode)
print("STDOUT:", p.stdout[-800:])
print("STDERR:", p.stderr[-1500:])
