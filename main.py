import subprocess

from src.pipeline.stage_0.alterable_config import generate_alterable_config

cmd = [
    "snakemake",
    "--snakefile", "Snakefile",
    "--cores", "4",
    "--resources", "mem_mb=25000"
]

def main():
    generate_alterable_config()
    subprocess.run(cmd, capture_output=False, text=True, check=True)

if __name__ == "__main__":
    main()
