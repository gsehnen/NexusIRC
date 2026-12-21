# Como contribuir

Use as [Discussões](https://github.com/gsehnen/NexusIRC/discussions) para perguntas e propostas iniciais. Para um erro reproduzível, abra uma [issue](https://github.com/gsehnen/NexusIRC/issues/new/choose). Falhas de segurança têm [um canal privado](SECURITY.md).

1. Crie um fork e uma branch a partir de `dev`.
2. Execute `./install.sh` no diretório do projeto. Abra o aplicativo com `./run.sh`.
3. Inclua um teste para cada comportamento novo e uma regressão para cada bug corrigido. Use serviços simulados, dados fictícios e arquivos temporários.
4. Execute a suíte e revise o que será incluído no commit.

   ```bash
   QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -v
   git diff --check
   git status --short
   ```

5. Abra um pull request para `dev`. Explique o efeito da alteração e como foi testada. Para alterações visuais, use capturas com dados fictícios.

Ao contribuir, você concorda em disponibilizar seu código sob a [GPL-3.0-only](LICENSE). Respeite o [código de conduta](CODE_OF_CONDUCT.md).

## Dependências

O `pyproject.toml` define as dependências diretas. O instalador usa `requirements.txt` com versões e hashes também para as dependências indiretas. Para regenerar o arquivo no Linux, use [uv](https://docs.astral.sh/uv/) e revise a diferença antes de enviar.

```bash
uv pip compile --universal --generate-hashes --no-header --upgrade --output-file requirements.txt pyproject.toml
```

## Fluxo de manutenção

O desenvolvimento acontece na `dev`. A `main` recebe as mudanças por pull request. Para entregar uma nova versão, siga o [guia de publicação](docs/RELEASES.md).
