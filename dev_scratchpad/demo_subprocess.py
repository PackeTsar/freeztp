import subprocess

result = subprocess.run(["apt"], capture_output=True, check=False)
print(result.stderr)
print(result.returncode)
print(result.stdout)
