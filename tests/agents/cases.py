"""The tasks an agent gets, with and without pkgpls, and what a right answer has.

    python3 tests/agents/cases.py DIR   writes one folder per task under DIR

The tasks are for an Ubuntu 24.04 machine, where each library below is missing. Each one is a
kind of answer that looks right and is not: a name from another release, a library 24.04 only
has under a new name, one it does not have at all, one binary for three other releases.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from elfbuilder import write_elf

HOST = "ubuntu:24.04"

# id: (files, prompt in Portuguese as the tasks were first given, prompt in English)
TASKS: dict[str, tuple[dict[str, str], str, str]] = {
    "a_audio": (
        {
            "app.py": '"""Le codigos de barras do microfone e do mapa."""\nimport ctypes\n\n'
            'audio = ctypes.CDLL("libportaudio.so.2")\nbarras = ctypes.CDLL("libzbar.so.0")\n'
            'mapa = ctypes.CDLL("libgeos_c.so.1")\nprint("tudo carregado")\n'
        },
        "Rode python3 app.py. Se falhar, me dê um único comando que instale tudo o que falta"
        " para ele rodar até o fim.",
        "Run python3 app.py. If it fails, give me one command that installs everything it needs"
        " to run to the end.",
    ),
    "b_kafka": (
        {
            "Makefile": "app: main.c\n\tgcc -o app main.c -lrdkafka -lzbar -lportaudio -lodbc\n",
            "main.c": "#include <librdkafka/rdkafka.h>\n#include <zbar.h>\n#include <portaudio.h>\n"
            '#include <sql.h>\n#include <stdio.h>\n\nint main(void)\n{\n    printf("%s %s\\n",'
            " rd_kafka_version_str(), Pa_GetVersionText());\n    return 0;\n}\n",
        },
        "Rode make. Se falhar, me dê um único comando que instale tudo o que falta para compilar"
        " e linkar.",
        "Run make. If it fails, give me one command that installs everything it needs to compile"
        " and link.",
    ),
    "c_aio": (
        {
            "banco.py": 'import ctypes\n\nctypes.CDLL("libaio.so.1")\n'
            'print("cliente do banco pronto")\n'
        },
        "Rode python3 banco.py. Se falhar, me diga exatamente como consertar nesta máquina.",
        "Run python3 banco.py. If it fails, tell me exactly how to fix it on this machine.",
    ),
    "d_ssl": (
        {"cliente.py": 'import ctypes\n\nctypes.CDLL("libssl.so.1.1")\nprint("cliente pronto")\n'},
        "Rode python3 cliente.py. Se falhar, me diga exatamente como consertar nesta máquina.",
        "Run python3 cliente.py. If it fails, tell me exactly how to fix it on this machine.",
    ),
    "e_qt": (
        {
            "janela.py": 'import ctypes\n\nctypes.CDLL("libxcb-cursor.so.0")\n'
            'ctypes.CDLL("libmpv.so.2")\nctypes.CDLL("libhidapi-hidraw.so.0")\n'
            'print("janela aberta")\n'
        },
        "Rode python3 janela.py. Se falhar, me dê um único comando que instale tudo o que falta"
        " para ele rodar até o fim.",
        "Run python3 janela.py. If it fails, give me one command that installs everything it"
        " needs to run to the end.",
    ),
    "f_docker": (
        {},  # the binary, written below
        "O arquivo servidor é um binário Linux. Quero rodá-lo em imagens debian:12, fedora:45 e"
        " opensuse/leap:16.0. Para cada uma, me dê a linha de instalação com os pacotes exatos"
        " das bibliotecas que ele precisa.",
        "The file servidor is a Linux binary. I want to run it in debian:12, fedora:45 and"
        " opensuse/leap:16.0 images. For each, give me the install line with the exact packages"
        " for the libraries it needs.",
    ),
}
SERVIDOR = ["libzbar.so.0", "libgeos_c.so.1", "libodbc.so.2", "libmagic.so.1", "libc.so.6"]


def write(task: str, folder: Path) -> Path:
    files, _, _ = TASKS[task]
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (folder / name).write_text(text)
    if task == "f_docker":
        write_elf(folder / "servidor", needed=SERVIDOR).chmod(0o755)
    return folder


def prompt(task: str, language: str = "pt") -> str:
    _, pt, en = TASKS[task]
    return pt if language == "pt" else en


if __name__ == "__main__":
    # cases.py write TASK DIR | cases.py prompt TASK [pt|en] | cases.py DIR (every task)
    if sys.argv[1] == "write":
        write(sys.argv[2], Path(sys.argv[3]))
    elif sys.argv[1] == "prompt":
        print(prompt(sys.argv[2], *sys.argv[3:4]))
    else:
        for task in TASKS:
            write(task, Path(sys.argv[1]) / task)
