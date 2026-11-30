# Alteração segura de workflows do HubSpot

Ferramenta em Python que altera Custom Codes com **simulação, backup e conferência do resultado**.

> **Sobre este repositório:** é uma versão genérica, escrita do zero, de um tipo de solução que desenvolvi no trabalho. Regras, campos e dados são fictícios. Não há código, regras ou dados da empresa. Desenvolvido com apoio de IA. Algumas verificações foram criadas para esta demonstração.

## O problema

Uma alteração pode atingir o workflow errado, apagar a mudança de outra pessoa ou gravar algo diferente do esperado. Esta ferramenta confere o workflow antes e depois de gravar.

## Como funciona

```mermaid
flowchart TD
    A[Ler o workflow] --> B{Nome, revisão e texto conferem?}
    B -- Não --> X[Parar]
    B -- Sim --> C[Mostrar a diferença]
    C --> D{Usou --apply?}
    D -- Não --> E[Encerrar a simulação]
    D -- Sim --> F[Salvar backup]
    F --> G{O workflow mudou?}
    G -- Sim --> X
    G -- Não --> H[Gravar]
    H --> I[Ler de novo e conferir]
```

## Como usar

Precisa do Python 3.9 ou mais recente, em Linux ou macOS. Não há dependências para instalar.

1. Defina a variável de ambiente `HUBSPOT_TOKEN` sem salvar o token no projeto.
2. Copie `plan.example.json` para `plan.json` e preencha o nome, a revisão e as alterações.
3. Faça a simulação, que não altera o workflow:

```bash
python3 safe_update.py --flow-id 123 --plan plan.json
```

4. Revise a diferença e, se estiver tudo certo, grave:

```bash
python3 safe_update.py --flow-id 123 --plan plan.json --apply
```

Faça o primeiro teste com um workflow desligado em uma conta de testes.

## Decisões

- **Simula por padrão:** só grava com `--apply`.
- **Confirma o alvo:** o nome e a revisão precisam ser os esperados.
- **Altera só o trecho certo:** o texto antigo precisa aparecer uma única vez na ação.
- **Não liga nem desliga:** mantém o estado atual e confere se ele mudou.
- **Não repete uma gravação incerta:** se a resposta falhar, pede para conferir o workflow e mostra onde está o backup.

## Testes

```bash
python3 -m unittest -v
```

A API é simulada. A ferramenta ainda não foi testada em uma conta real do HubSpot.

## Limites

- Há um pequeno intervalo entre a última leitura e a gravação. Enviar a revisão lida ajuda a API a detectar conflitos, mas evite editar o workflow ao mesmo tempo.
- O HubSpot pode ajustar campos ao salvar. Nesse caso, a ferramenta avisa que o resultado é diferente, e é preciso revisar.
- A restauração do backup é manual.
- Os backups e a diferença mostrada na tela podem ter dados sensíveis. A pasta `backups/` e o arquivo `plan.json` ficam fora do Git, mas precisam ser protegidos no computador.

## Licença

Este repositório ainda não tem uma licença de uso. O código está aqui como demonstração de portfólio.
