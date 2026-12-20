import build_translations as bt

PO = r"""
msgid ""
msgstr "Language: pt_BR\n"

#: shell.c:1
#, c-format
msgid "%s: command not found"
msgstr "%s: comando não encontrado"

#, fuzzy
msgid "cannot open shared object file"
msgstr "errado"

msgid ""
"error while loading "
"shared libraries"
msgstr ""
"erro ao carregar bibliotecas "
"compartilhadas"

msgid "%P: cannot find %s: %E\n"
msgstr "%P: não foi possível localizar %s: %E\n"
"""


def test_reads_translated_messages_but_not_fuzzy_ones():
    messages = bt.parse_po(PO)
    assert messages["%s: command not found"] == "%s: comando não encontrado"
    assert messages["error while loading shared libraries"] == (
        "erro ao carregar bibliotecas compartilhadas"
    )
    assert "cannot open shared object file" not in messages


def test_the_fixed_words_of_a_message_stand_for_it():
    assert bt.words("%s: comando não encontrado") == "comando não encontrado"
    assert bt.words("%P: não foi possível localizar %s: %E\n") == "não foi possível localizar"
    assert bt.words("%s\uff1a未找到命令") == "未找到命令"


def test_each_translation_leads_back_to_the_english_words():
    pairs = bt.build({domain: bt.parse_po(PO) for domain in ("bash", "libc", "ld")})
    assert pairs["comando não encontrado"] == "command not found"
    assert pairs["não foi possível localizar"] == "cannot find"
    assert pairs["erro ao carregar bibliotecas compartilhadas"] == (
        "error while loading shared libraries"
    )


def test_short_or_untranslated_words_are_left_out():
    assert bt.build({"bash": {"%s: command not found": "%s: command not found"}}) == {}
    assert bt.build({"bash": {"%s: command not found": "%s: x"}}) == {}
