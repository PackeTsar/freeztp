from pathlib import Path

path_script = Path(__file__).resolve().parent
script_name = Path(__file__).resolve()

print(str(path_script))
print(str(script_name))
