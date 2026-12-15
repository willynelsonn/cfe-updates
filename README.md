# FolhaWeb

Sistema web de departamento pessoal: cadastro de empresas e funcionários, cálculo
da folha mensal, holerites e envio ao **eSocial** (leiaute S-1.3). A **DCTFWeb** e
a guia do **FGTS Digital** são montadas pelo governo a partir desses eventos, e o
sistema mostra uma prévia dos valores para conferência.

> **Status: primeira versão (MVP).** O sistema calcula a folha mensal e gera, assina
> e transmite os eventos, mas ainda **não foi testado contra o webservice real do
> eSocial**. Antes de usar com dados reais: teste em **produção restrita** com o
> certificado da empresa e confira tudo com um contador.

## O que já faz

| Área | Funcionalidades |
|---|---|
| Automação | Admissão, férias e desligamento vão sozinhos para o eSocial ao salvar. Botão **Apurar e enviar** calcula, fecha e transmite a folha. Uma fila respeita a ordem exigida pelo governo (cada evento só sai depois que os que ele precisa foram aceitos) e acompanha os retornos sozinha |
| Empresas | Várias empresas (escritório contábil), CNPJ alfanumérico, Simples/Lucro, RAT/FAP, terceiros, certificado A1 com senha criptografada, opção "já cadastrada no eSocial por outro sistema" para migrar do Domínio |
| Funcionários | Cadastro completo para o S-2200, dependentes (IRRF e salário-família), cargos com CBO, desligamento |
| Folha mensal | Salário proporcional, horas extras 50%/100%, DSR, adicional noturno, insalubridade, periculosidade, faltas, vale-transporte, lançamentos livres |
| Férias | Programação com conferência da CLT (arts. 130, 134, 135, 137, 143 e 145), período aquisitivo sugerido, médias de variáveis, 1/3, abono pecuniário, INSS e IRRF, divisão do gozo entre meses, aviso e recibo para imprimir e S-2230 |
| 13º salário | 1ª parcela na folha do mês (natureza 5504, até 30/11), 2ª parcela com INSS e IRRF exclusivos e desconto do adiantamento (5001/9214), S-1200 e S-1299 anuais |
| Impostos 2026 | INSS progressivo, IRRF com a redução da Lei 15.270/2025, salário-família, FGTS 8% (aprendiz 2%) |
| Rescisão | TRCT por motivo (sem justa causa, justa causa, pedido de demissão, acordo 484-A, término e antecipação de contrato a termo, culpa recíproca, falecimento): aviso proporcional (Lei 12.506) com projeção, saldo, 13º e férias proporcionais, férias vencidas (em dobro se o prazo passou), arts. 479/480, desconto de aviso não cumprido, INSS/IRRF separados para o 13º, FGTS do mês e multa de 40%/20%, prazo de 10 dias, S-2299 com as verbas e pagamento no S-1210 (tpPgto 2) |
| Custos | Custo mensal real de cada funcionário (salário, encargos patronais, FGTS, provisões de 13º/férias/multa e benefícios), custo da equipe por cargo e simulador "quanto custa contratar" |
| Painel | Indicadores, gráfico de custo da folha em 12 meses, agenda de prazos legais, pendências, composição do custo, custo por cargo, status do eSocial; modo claro/escuro e celular |
| Guias | DARF da DCTFWeb e GFD do FGTS Digital com valores estimados e vencimentos; DARF em PDF pela API Integra Contador (SERPRO), quando contratada |
| Conformidade | Painel de pendências legais com base legal: admissão fora do prazo, salário abaixo do mínimo, jornada, idade, férias vencidas e a vencer, 13º, prazos do eSocial, 5º dia útil, guias vencendo |
| eSocial | S-1000, S-1005, S-1010, S-1020, S-2200, S-2230, S-2299, S-1200, S-1210 e S-1299, validados nos XSDs oficiais, assinados e transmitidos em lotes |

## Ainda não faz (próximos passos sugeridos)

1. Rescisão de contrato intermitente, de aprendiz e por motivos não listados; homologação/seguro-desemprego (informados pelo próprio eSocial).
2. **Retificação** de folha já enviada (S-1200 com `indRetif = 2`) e exclusão de eventos (S-3000).
3. Afastamentos por doença/maternidade (S-2230 com outros motivos), alterações contratuais (S-2205/S-2206) e SST (S-2210/S-2220/S-2240).
4. Férias em dobro, férias coletivas, pensão alimentícia, consignado, horistas e intermitentes.
5. Feriados nacionais e municipais nos prazos (hoje só sábados e domingos são considerados).
6. Leitura dos totalizadores S-5001/S-5011 para conferir automaticamente com a prévia.
7. GFD do FGTS Digital emitida pelo sistema: o governo não oferece API pública; hoje o FolhaWeb calcula e leva até o portal.

## Pontos para o contador confirmar antes da produção

Pesquisei a regra vigente, mas estes itens não puderam ser conferidos no texto oficial a partir do ambiente onde o sistema foi feito:

- **Fim da escala 6x1 (EC 141/2026):** o DSR sobre horas extras continua contando o sábado como dia útil; a emenda não diz se o segundo dia de descanso entra na conta. Em dezembro de 2026 o divisor usado no mês inteiro é 210. O salário mínimo proporcional passa a ser calculado sobre 42h. Os dias 16/12/2026 e 16/12/2027 são contagem do sistema.
- Rubricas de férias da NT S-1.3 04/2025: adiantamento **1015**, gozo **1016/1017** e compensação **9221**, além das incidências escolhidas para elas (`folha/models.py`, `RUBRICAS_PADRAO`).
- Abono pecuniário com natureza **1023** e incidência de IRRF **74** (isento).
- Rescisão: naturezas **6006/6007** (férias indenizadas), **6129** (art. 479) e **9299** (desconto de aviso), e incidência de IRRF **73** para verbas indenizatórias. As naturezas 6000 a 6003 foram conferidas na Tabela 03.
- Retenção antecipada do INSS das férias com natureza **9200** (rubrica 9209), quando o gozo é em mês seguinte ao pagamento.
- A redução da Lei 15.270/2025 aplicada ao **13º** e às **férias** (`redutor_irrf_13` e `redutor_irrf_ferias` em `folha/tabelas.py`).
- O nome do serviço do Integra Contador para o DARF (`GERARGUIA31`, configurável).

Todas as rubricas podem ser editadas na tela **Rubricas**. Teste tudo primeiro em **produção restrita**.

## Jeito fácil no Windows (dois cliques)

1. Instale o [Python](https://www.python.org/downloads/) (marque "Add python.exe to PATH") e o
   [Git](https://git-scm.com/download/win).
2. Baixe o projeto uma vez (no PowerShell, dentro de Documentos):
   `git clone https://github.com/willynelsonn/cfe-updates.git`
3. Abra a pasta `cfe-updates` e dê **dois cliques em `FolhaWeb.bat`**.

O `FolhaWeb.bat` faz tudo sozinho toda vez que é aberto: baixa as atualizações, prepara o ambiente
do Python na primeira vez, instala as bibliotecas, atualiza o banco, pede para criar o seu usuário
se ainda não houver nenhum, cria o atalho **FolhaWeb** na Área de Trabalho e abre o sistema no
navegador. Depois da primeira vez, é só usar o atalho. Deixe a janela preta aberta enquanto usa o
sistema; para encerrar, feche a janela.

## Publicar na internet a partir do seu servidor (Windows)

O sistema roda no seu servidor e os dados ficam nele. O **Cloudflare Tunnel** (gratuito) cria o
endereço `https://` na internet sem abrir portas no roteador e sem IP fixo.

1. No servidor, faça os passos 1 e 2 do item anterior (Python, Git e `git clone`).
2. Dê **dois cliques em `Servidor.bat`**. Na primeira vez ele:
   - cria o arquivo `.env` com uma chave secreta nova (guarde uma cópia em local seguro);
   - pede para criar o seu usuário (use senha forte: o sistema vai ficar na internet);
   - baixa o `cloudflared` para a pasta `tools`.
3. No fim aparece o endereço `https://….trycloudflare.com`. Ele já fica copiado e salvo no arquivo
   `ENDERECO.txt`. Abra esse endereço no celular ou em outro computador.

Toda vez que é aberto, o `Servidor.bat` também baixa as atualizações, faz backup na pasta `backups`
e liga a fila do eSocial a cada 5 minutos (registro em `tools\fila.log`). Fechar a janela tira o
sistema do ar.

**Ligar sozinho com o Windows (opcional):** com o `Servidor.bat` fechado, dê dois cliques em
`InstalarNoServidor.bat` e aceite o pedido de administrador. O sistema passa a ligar quando o
Windows inicia (mesmo sem ninguém logado), religa sozinho se cair e faz backup todo dia às 2h.
O registro fica em `tools\servidor.log`. Para desfazer: `InstalarNoServidor.bat /remover`.

**Endereço fixo com domínio próprio (recomendado para uso diário):** o endereço `trycloudflare.com`
é provisório e muda sempre que o servidor reinicia. Para um endereço fixo, como
`folha.seudominio.com.br`:

1. Crie uma conta grátis na [Cloudflare](https://dash.cloudflare.com/sign-up), clique em
   **Add a domain**, digite o seu domínio e escolha o plano **Free**.
2. A Cloudflare mostra dois servidores DNS (ex.: `ana.ns.cloudflare.com`). No
   [Registro.br](https://registro.br), abra o domínio › **DNS › Alterar servidores DNS** e troque
   pelos dois da Cloudflare. **Antes, confira na Cloudflare se os registros MX e TXT do seu e-mail
   foram copiados**; se faltar algum, adicione lá, senão o e-mail do domínio para de funcionar.
3. Espere o domínio aparecer como **Active** na Cloudflare (de minutos a algumas horas).
4. No servidor, dê dois cliques em **`ConfigurarDominio.bat`**, digite o endereço
   (ex.: `folha.seudominio.com.br`) e autorize no navegador que abrir. Ele cria o túnel, aponta o
   endereço e ajusta o `.env` sozinho.
5. Feche e abra o `Servidor.bat` de novo (ou reinicie o servidor, se usou o instalador).

Alternativa manual: crie o túnel em [Cloudflare One](https://one.dash.cloudflare.com/) ›
**Networks › Tunnels**, aponte o *Public hostname* para `http://localhost:8000`, cole o token em
`FOLHA_CLOUDFLARE_TOKEN=` no `.env` e acrescente o domínio em `FOLHA_ALLOWED_HOSTS` e
`FOLHA_CSRF_TRUSTED_ORIGINS`.

**Segurança já ligada no modo servidor:** HTTPS pela Cloudflare, cookies seguros, sessão que expira
em 8 horas, bloqueio de 15 minutos após 5 senhas erradas (por usuário e por IP), proteção contra
a página ser aberta dentro de outro site e erros gravados em `folhaweb.log` sem mostrar detalhes
técnicos na tela. Não use o usuário `admin`/`admin` dos dados de demonstração em um servidor
publicado.

## Publicar na nuvem (Render + Supabase)

O sistema fica no **Render** (hospedagem) e os dados no **Supabase** (banco PostgreSQL). Não precisa
deixar nenhum computador ligado. O plano grátis dos dois serve para começar.

**1. Banco no Supabase**
1. Entre em [supabase.com](https://supabase.com) › **Start your project** e use **Continue with GitHub**.
2. **New project**: nome `folhaweb`. Em **Database Password** crie uma senha **só com letras e
   números** e guarde. Em **Region** escolha **East US (North Virginia)**, a mesma região do Render,
   para o sistema ficar rápido.
3. Com o projeto criado, clique em **Connect** (no topo) › **Connection string** › **URI**, escolha
   **Session pooler** e copie o endereço. Troque `[YOUR-PASSWORD]` pela senha do passo 2.

**2. Site no Render**
1. Entre em [render.com](https://render.com) com **GitHub** e autorize o repositório `cfe-updates`.
2. **New + › Blueprint**, escolha o repositório. O Render lê o arquivo `render.yaml` e pede:
   - `FOLHA_DATABASE_URL`: o endereço do Supabase do passo 1.3;
   - `DJANGO_SUPERUSER_USERNAME` e `DJANGO_SUPERUSER_PASSWORD`: o usuário e a senha para entrar no sistema.
     Esses valores só criam o usuário na primeira vez. Depois, troque a senha no próprio sistema, no
     menu da conta › **Alterar senha**. Esqueceu a senha? Em Render › Environment ponha a senha nova
     em `DJANGO_SUPERUSER_PASSWORD`, acrescente `FOLHA_REDEFINIR_SENHA` = `sim` e salve; depois de
     entrar, apague o `FOLHA_REDEFINIR_SENHA`.
3. **Apply**. Em uns 5 minutos o site fica no endereço `https://folhaweb-….onrender.com` mostrado no painel.

**E-mail** (convites, avisos e "Esqueci minha senha"). O Render grátis bloqueia as portas 465 e 587,
por isso use a 2587. Com o [Resend](https://resend.com), em Render › Environment:
`FOLHA_EMAIL_HOST` = `smtp.resend.com`, `FOLHA_EMAIL_PORTA` = `2587`, `FOLHA_EMAIL_USUARIO` = `resend`,
`FOLHA_EMAIL_SENHA` = a chave de API criada no Resend, `FOLHA_EMAIL_REMETENTE` = um endereço do
domínio verificado no Resend. Para entrar com o seu e-mail, ponha `DJANGO_SUPERUSER_EMAIL`.
Sem `FOLHA_EMAIL_HOST` o sistema não oferece e-mail.

Cada `git push` na `main` atualiza o site sozinho. O sistema cria as tabelas, o primeiro usuário e
**fecha a API pública do Supabase** (RLS ligado e sem acesso para `anon`/`authenticated`), para
ninguém ler os dados por fora. Os certificados A1 ficam guardados dentro do banco, porque o disco
do Render é apagado a cada atualização.

Limites do plano grátis: o Render "dorme" após 15 minutos sem acesso (a primeira abertura depois
disso leva cerca de 1 minuto) e o Supabase pausa projetos sem uso por 7 dias (é só reativar no
painel). A fila do eSocial anda enquanto o sistema estiver aberto no navegador. Domínio próprio:
Render › Settings › Custom Domains; depois acrescente o domínio em `FOLHA_ALLOWED_HOSTS` e
`FOLHA_CSRF_TRUSTED_ORIGINS`.

## Como rodar

Requisitos: Python 3.11+.

```bash
python3 -m venv .venv
```

```bash
source .venv/bin/activate
```

```bash
pip install -r requirements.txt
```

```bash
python manage.py migrate
```

Para conhecer o sistema com uma empresa fictícia (o usuário você cria com `createsuperuser`, logo abaixo):

```bash
python manage.py dados_demo
```

Ou crie seu próprio usuário:

```bash
python manage.py createsuperuser
```

```bash
python manage.py runserver
```

Acesse http://127.0.0.1:8000.

Para o envio continuar mesmo com o navegador fechado, agende a fila no servidor (a cada 5 minutos):

```bash
*/5 * * * * cd /caminho/do/folhaweb && python manage.py processar_esocial
```

Testes automáticos:

```bash
python manage.py test
```

### Produção

No Windows, use o `Servidor.bat` (item acima). Em outro servidor, use as variáveis de
`.env.example`, rode `python manage.py collectstatic` e `python manage.py servir` (Waitress em
127.0.0.1:8000) atrás de um proxy HTTPS (Cloudflare Tunnel, nginx etc.).
`python manage.py backup` gera um `.zip` com o banco, os certificados e o `.env` na pasta `backups`.
**Faça backup do banco e da pasta de certificados**: a senha do certificado é cifrada com
a `FOLHA_SECRET_KEY`. Se ela mudar, será preciso reenviar o certificado.

## Cliente usando o sistema

Em Empresas, editar, há duas opções, desligadas no começo:

- **Cliente usa o sistema completo**: quem foi convidado lança funcionários, cargos, folha (calcular), férias, rescisão e vê holerites e relatórios, só das empresas dele.
- **Cliente pode enviar ao eSocial**: ligue depois de enviar o primeiro mês. Permite fechar a folha e enviar; pode ser desligada a qualquer momento.

Deixe o "envio automático" da empresa ligado: é ele que põe os lançamentos na fila do eSocial (desligado, admissão, férias e rescisão não geram evento). Com a primeira opção ligada e a segunda desligada, nada daquela empresa vai sozinho, nem o que o escritório lançar: fica na fila e o escritório envia em eSocial, "Enviar e atualizar". Empresas, certificado, rubricas, guias, cancelamentos, importação e convites ficam só com o escritório.

## Convenções coletivas

Menu Mais, "Convenções coletivas". O Mediador (MTE) recusa acesso por programa, então a busca é manual: o sistema abre o Mediador, mostra o CNPJ do sindicato e guarda o que você achar (PDF, vigência, data-base, piso). Avisa quando a vigência vence em 60 dias. O aviso de salário abaixo do piso vem desligado em cada convenção. Nada aqui muda o cálculo da folha.

## Ajustar jornada (fim da escala 6x1)

Em Pessoas, "Ajustar jornada" (só o escritório): marque quem está acima de 42h, informe as horas e o novo horário, confira a prévia e confirme. O salário não muda; com o envio automático ligado, gera o S-2206 valendo de 16/12/2026. A tela não abre enquanto houver folha anterior a dezembro/2026 sem fechar, porque o cadastro guarda uma jornada só.

## Relatórios

Menu **Relatórios**: todos podem ser impressos, salvos em PDF (Imprimir › Salvar como PDF) ou
baixados para o Excel.

- **Folha do mês:** resumo por rubrica, folha analítica (todos os holerites), relação de líquidos
  com dados bancários, INSS (empregados e patronal), IRRF, FGTS, encargos e guias.
- **Anuais:** ficha financeira (mês a mês por rubrica), resumo anual com custo total, informe de
  rendimentos (conferência para o IR), 13º salário, férias e rescisões do ano.
- **Controle:** provisão de férias e 13º com encargos, controle de férias vencidas/a vencer,
  contratos de experiência a vencer e custos da equipe.
- **Pessoas:** relação de funcionários, admissões e desligamentos, aniversariantes e dependentes.

## Roteiro de uso

1. Cadastre a empresa e envie o certificado digital A1 (`.pfx`). Se ela já estiver no eSocial por outro sistema (por exemplo, o Domínio), marque "empresa já cadastrada no eSocial".
2. Cadastre cargos e funcionários. A admissão vai sozinha para o eSocial. Para quem já foi enviado pelo outro sistema, marque "admissão já enviada".
3. Todo mês, em **Folha do mês**, lance horas extras e faltas e clique em **Apurar e enviar**.
4. Quando o eSocial aceitar o fechamento, clique em **Gerar guias** e pague o DARF e a GFD até o dia 20.
5. Férias: **Programar férias** (o sistema bloqueia o que a CLT não permite). 13º: informe a 1ª parcela na folha de novembro e apure a 2ª parcela em **13º salário** até 20/12.
6. Resolva o que aparecer em **Pendências legais**, na tela inicial.

O ambiente padrão é a **produção restrita** (testes). Mude para **Produção** no cadastro da empresa só depois de validar.

## Estrutura

```
config/      configurações, URLs e painel inicial
empresas/    empregadores, certificado digital, validação de CPF/CNPJ
pessoal/     funcionários, dependentes e cargos
folha/       rubricas, competências, motor de cálculo (calculo.py), tabelas legais (tabelas.py)
esocial/     geração dos XMLs, assinatura, validação XSD, webservice SOAP, lotes
  schemas/   XSDs oficiais do eSocial S-1.3 e do lote de envio
templates/   telas (HTML)
```

## Manutenção anual das tabelas

As faixas de INSS, IRRF, salário mínimo e salário-família ficam em `folha/tabelas.py`. Todo
começo de ano é preciso incluir a tabela nova. Se faltar a tabela do ano, o sistema usa a
mais recente e mostra um aviso na tela da competência. Valores de 2026 usados:

- Salário mínimo R$ 1.621,00 (Decreto 12.797/2025).
- INSS: 7,5% até 1.621,00; 9% até 2.902,84; 12% até 4.354,27; 14% até 8.475,55 (Portaria Interministerial MPS/MF 13/2026).
- IRRF: tabela vigente desde 05/2025 (isento até 2.428,80; desconto simplificado 607,20; dependente 189,59) com a redução mensal da Lei 15.270/2025 (até R$ 312,89 para rendimentos até R$ 5.000; `978,62 − 0,133145 × rendimento` entre R$ 5.000,01 e R$ 7.350).
- Salário-família: R$ 67,54 por filho, para remuneração até R$ 1.980,38.

Confira esses números na fonte oficial antes de usar. A redução do IRRF é calculada sobre o
rendimento tributável bruto do mês.

## Visual e movimento

- **Seis cores de sistema** (Laranja, Azul, Verde, Roxo, Rosa e Grafite) e aparência clara, escura ou
  automática, escolhidas no menu da conta (círculo com as iniciais) e salvas no navegador. A cor
  padrão é a Grafite (preto e branco); para mudar o padrão de todos, defina `FOLHA_COR_PADRAO`. Cada cor
  reordena a paleta dos gráficos numa ordem validada para daltonismo nos modos claro e escuro.
- Navegação em pílula no topo (a pílula escura desliza até o item sob o mouse), cartões amplos e
  um único destaque laranja por página; tipografia Plus Jakarta Sans com títulos em Instrument Serif
  itálico (Google Fonts, com fonte do sistema como reserva). Modo claro e escuro.
- Animações com **GSAP 3.13** (`static/vendor/gsap`, licença sem custo da GreenSock): entrada da página
  em cascata, títulos que sobem de uma máscara, números que contam até o valor, barras que crescem e
  revelação ao rolar (ScrollTrigger). Tudo respeita "reduzir movimento" do sistema e a impressão.
  Regras em `static/js/movimento.js`.
- Tela de login com uma cena **Three.js r170** (`static/vendor/three`, licença MIT): um campo de pontos
  em onda que acompanha o mouse (`static/js/login3d.js`).
- Gráficos em SVG próprio (`static/js/graficos.js`) com a paleta validada para daltonismo.

## Notas técnicas

- **Assinatura digital**: XMLDSig envelopada (`Reference URI=""`), RSA-SHA256, C14N inclusiva e
  `<Signature>` sem prefixo, como o eSocial exige. O algoritmo foi implementado direto em
  `esocial/assinatura.py` porque o libxml2 2.14 gera `xmlns=""` indevido ao canonicalizar o
  `<SignedInfo>`, o que invalidaria a assinatura. Os testes conferem a assinatura com um
  verificador independente, baseado na biblioteca padrão do Python.
- **S-1210** segue o regime de caixa: fica no mês do **pagamento**. O salário de outubro pago em 05/11
  entra no S-1210 de novembro, junto com as férias e a 1ª parcela do 13º pagas em novembro. Por isso a
  folha de um mês só fecha depois das folhas cujos pagamentos caem nele.
- **INSS das férias**: retido no recibo e acertado na folha do mês do gozo, para o líquido nunca ficar negativo.
- O TLS dos servidores do eSocial usa a cadeia ICP-Brasil. Se o servidor não a reconhecer, aponte
  `FOLHA_ESOCIAL_CA_BUNDLE` para um `.pem` com as ACs da ICP-Brasil.
- Os XSDs em `esocial/schemas/` são os publicados pelo governo, obtidos do projeto
  [nfephp-org/sped-esocial](https://github.com/nfephp-org/sped-esocial).
