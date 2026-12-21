# Publicar uma versão do NexusIRC

## Trabalhar na dev

A cópia de desenvolvimento usa a branch `dev`. Para conferir a branch atual e atualizar sua cópia antes de começar, execute

```bash
git status --short --branch
git switch dev
git pull --ff-only origin dev
```

Durante o desenvolvimento, adicione arquivos específicos com `git add`, confira `git diff --cached`, faça o commit e envie com `git push origin dev`. Acompanhe os [testes da dev](https://github.com/gsehnen/NexusIRC/actions/workflows/ci.yml?query=branch%3Adev).

## Preparar as novidades

Quando decidir publicar, escolha uma versão maior no formato `X.Y.Z`. Escreva uma novidade por argumento. Por exemplo, para preparar a versão seguinte à 0.1.0, execute

```bash
python3 -m scripts.release prepare 0.1.1 "Melhora a leitura dos tópicos." "Corrige o contador de privados."
git diff -- nexusirc/__init__.py CHANGELOG.md
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -v
git add nexusirc/__init__.py CHANGELOG.md
git commit -m "Prepara o NexusIRC 0.1.1"
git push origin dev
```

Substitua as frases pelas mudanças reais. O comando atualiza `nexusirc/__init__.py` e inclui as notas no topo de `CHANGELOG.md`. Para ajustar apenas o texto antes da publicação, edite esse arquivo. Confira o resultado com `python3 -m scripts.release notes`.

## Revisar e publicar

1. Abra o [PR de dev para main](https://github.com/gsehnen/NexusIRC/compare/main...dev?expand=1). Confira o código e as notas.
2. Aguarde **Validar**. A suíte usa Python 3.10, 3.11 e 3.12. O pip-audit consulta vulnerabilidades conhecidas, o Bandit bloqueia achados de gravidade média ou alta, o Gitleaks procura segredos e o CodeQL analisa Python e Actions. O PR também passa pela revisão de dependências.
3. Resolva as conversas e faça o merge. Use **Create a merge commit** para preservar a história da branch compartilhada. Na `main`, os testes rodam novamente. Uma versão maior gera a tag, o pacote de código-fonte, o `SHA256SUMS` e as [notas da versão](https://github.com/gsehnen/NexusIRC/releases). A versão já publicada é ignorada.
4. Confira a publicação e sincronize a `dev` com `git fetch origin`, `git merge --ff-only origin/main` e `git push origin dev` enquanto a `dev` não tiver avançado.

Se a publicação falhar, consulte [Actions](https://github.com/gsehnen/NexusIRC/actions/workflows/ci.yml). Verifique se existe um rascunho para a versão. Resolva o erro e execute **Run workflow** na `main` para repetir as verificações e tentar publicar. O primeiro envio para um repositório vazio apenas executa as verificações.

Mantenha a [imutabilidade das versões](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases) ligada. Para corrigir um pacote publicado, lance outra versão. Para conferir um download, salve o pacote e o arquivo de somas na mesma pasta e execute `sha256sum --check SHA256SUMS`.
