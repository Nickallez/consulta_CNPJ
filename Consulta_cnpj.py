"""
Consulta CNPJ - Versão GUI v2
Desenvolvido para uso interno corporativo.

ALTERAÇÕES v2 (ajustes de interface apenas):
  - Tema escuro (dark mode) em toda a aplicação
  - Fluxo de duas telas: Tela 1 (entrada) → Tela 2 (resultado)
  - Campo CNPJ sem máscara automática (aceita digitação e Ctrl+V livre)
  - Botão "Consultar" centralizado e na cor verde
  - Botão "Nova Consulta" apenas na tela de resultado (cor azul)
  - Toda lógica de API, validação e formatação mantida sem alterações
"""

import tkinter as tk
from tkinter import ttk
import threading
import re
import json
import urllib.request
import urllib.error


# ──────────────────────────────────────────────
#  CONFIGURAÇÕES  (sem alteração)
# ──────────────────────────────────────────────
API_URL         = "https://www.receitaws.com.br/v1/cnpj/{cnpj}"
REQUEST_TIMEOUT = 15


# ──────────────────────────────────────────────
#  VALIDAÇÃO DE CNPJ  (sem alteração)
# ──────────────────────────────────────────────

def _sanitize_cnpj(raw: str) -> str:
    """
    Remove TUDO que não for dígito ASCII (0-9).

    Trata casos reais de Ctrl+V a partir de PDFs, planilhas e sites:
      - Espaços normais e não-quebráveis (\u00a0, \u202f, \u2007…)
      - Tabulações, quebras de linha (\t, \r, \n)
      - Caracteres de largura zero (\u200b, \u200c, \u200d, \ufeff…)
      - Pontuação da máscara (. / -)
      - Qualquer outro caractere não numérico

    Estratégia: encode para ASCII ignorando tudo fora do intervalo,
    depois filtra apenas os dígitos — dois filtros em camadas.
    """
    if not isinstance(raw, str):
        return ""
    # Camada 1 — normaliza unicode: converte caracteres visualmente
    # similares a espaço e remove marcadores invisíveis
    cleaned = raw.strip()
    # Camada 2 — remove todos os caracteres não-ASCII de forma segura
    ascii_only = cleaned.encode("ascii", errors="ignore").decode("ascii")
    # Camada 3 — mantém apenas dígitos 0-9
    return re.sub(r"[^0-9]", "", ascii_only)


def _validate_cnpj(cnpj_digits: str) -> bool:
    """
    Valida CNPJ usando o algoritmo oficial da Receita Federal.
    Retorna True se válido, False caso contrário.

    CORREÇÃO v2.1 — pesos corrigidos conforme tabela oficial:
      1º dígito verificador: pesos 5,4,3,2,9,8,7,6,5,4,3,2  (base = 12 dígitos)
      2º dígito verificador: pesos 6,5,4,3,2,9,8,7,6,5,4,3,2 (base = 13 dígitos)

    O código anterior usava range(length+1, 1, -1) que produzia pesos
    [13,12,11,...,2] — INCORRETO para CNPJ (esse seria o padrão de CPF
    sem o ajuste de módulo). Os pesos do CNPJ seguem ciclo 2-9 com início
    diferente para cada dígito, conforme IN RFB nº 1.183/2011.
    """
    if len(cnpj_digits) != 14:
        return False

    # Rejeita sequências com todos os dígitos iguais (ex: 00000000000000)
    if len(set(cnpj_digits)) == 1:
        return False

    # Tabelas de pesos oficiais da Receita Federal
    PESOS_D1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]        # para os 12 primeiros
    PESOS_D2 = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]     # para os 13 primeiros

    def calc_digito(base: str, pesos: list) -> int:
        total = sum(int(base[i]) * pesos[i] for i in range(len(pesos)))
        resto = total % 11
        return 0 if resto < 2 else 11 - resto

    d1 = calc_digito(cnpj_digits[:12], PESOS_D1)
    d2 = calc_digito(cnpj_digits[:13], PESOS_D2)

    return cnpj_digits[12] == str(d1) and cnpj_digits[13] == str(d2)


def _format_cnpj(digits: str) -> str:
    """Formata 14 dígitos como XX.XXX.XXX/XXXX-XX."""
    return f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}"


# ──────────────────────────────────────────────
#  CAMADA DE API  (sem alteração)
# ──────────────────────────────────────────────

class ApiError(Exception):
    pass


def _fetch_cnpj(cnpj_digits: str) -> dict:
    """
    Consulta a ReceitaWS e retorna o dict com os dados.
    Lança ApiError em caso de falha.
    """
    url = API_URL.format(cnpj=cnpj_digits)
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "ConsultaCNPJ/2.0", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise ApiError(
                "Limite de consultas excedido.\n"
                "Aguarde 1 minuto antes de tentar novamente."
            )
        raise ApiError(f"Erro HTTP {e.code} ao acessar a API.")
    except urllib.error.URLError:
        raise ApiError(
            "Sem conexão com a internet ou API indisponível.\n"
            "Verifique sua conexão e tente novamente."
        )
    except json.JSONDecodeError:
        raise ApiError("A API retornou uma resposta inválida. Tente novamente.")
    except Exception:
        raise ApiError("Erro inesperado ao consultar a API. Tente novamente.")

    if data.get("status") == "ERROR":
        raise ApiError(data.get("message", "CNPJ não encontrado."))

    return data


# ──────────────────────────────────────────────
#  FORMATAÇÃO DOS DADOS  (sem alteração)
# ──────────────────────────────────────────────

def _safe(value, fallback="Não informado"):
    v = str(value).strip() if value else ""
    return v if v and v.upper() not in ("", "NONE", "N/A", "NULL") else fallback


def _format_result(data: dict) -> str:
    """Converte o dict da API em texto legível."""
    lines = []

    def section(title):
        lines.append("")
        lines.append(f"{'─' * 40}")
        lines.append(f"  {title}")
        lines.append(f"{'─' * 40}")

    def field(label, value):
        lines.append(f"  {label:<22} {_safe(value)}")

    section("📋  IDENTIFICAÇÃO")
    field("CNPJ:", _format_cnpj(_sanitize_cnpj(data.get("cnpj", ""))))
    field("Razão Social:", data.get("nome"))
    field("Nome Fantasia:", data.get("fantasia") or "Não informado")
    field("Natureza Jurídica:", data.get("natureza_juridica"))
    field("Porte:", data.get("porte"))

    section("🔎  SITUAÇÃO CADASTRAL")
    situacao = _safe(data.get("situacao"))
    emoji = "✅" if situacao.upper() == "ATIVA" else "❌"
    field("Situação:", f"{emoji} {situacao}")
    field("Data Situação:", data.get("data_situacao"))
    field("Motivo:", data.get("motivo_situacao") or "—")

    section("📍  ENDEREÇO")
    logradouro  = _safe(data.get("logradouro"))
    numero      = _safe(data.get("numero"))
    complemento = data.get("complemento") or ""
    bairro      = _safe(data.get("bairro"))
    municipio   = _safe(data.get("municipio"))
    uf          = _safe(data.get("uf"))
    cep         = _safe(data.get("cep"))
    endereco = f"{logradouro}, {numero}"
    if complemento:
        endereco += f" - {complemento}"
    field("Endereço:", endereco)
    field("Bairro:", bairro)
    field("Cidade / UF:", f"{municipio} / {uf}")
    field("CEP:", cep)

    section("📞  CONTATO")
    field("Telefone:", data.get("telefone"))
    field("E-mail:", data.get("email"))

    section("🏭  ATIVIDADE ECONÔMICA")
    cnae = data.get("atividade_principal", [{}])
    if cnae:
        c = cnae[0]
        field("CNAE Principal:", f"{c.get('code','')} – {c.get('text','')}")
    secundarias = data.get("atividades_secundarias", [])
    if secundarias and secundarias[0].get("code", "0") != "0":
        lines.append(f"  {'CNAEs Secundários':<22}")
        for at in secundarias[:5]:
            lines.append(f"    • {at.get('code','')} – {at.get('text','')[:60]}")

    section("💰  REGIME TRIBUTÁRIO")
    simples = data.get("simples", {}) or {}
    mei     = data.get("mei", {}) or {}
    field("Simples Nacional:", "✅ Optante" if simples.get("optante") else "❌ Não optante")
    field("MEI:", "✅ Sim" if mei.get("optante") else "❌ Não")

    socios = data.get("qsa", [])
    if socios:
        section("👥  QUADRO SOCIETÁRIO (QSA)")
        for s in socios:
            lines.append(f"  • {_safe(s.get('nome'))}  [{_safe(s.get('qual'))}]")

    section("📅  DATAS")
    field("Abertura:", data.get("abertura"))
    field("Última atualização:", data.get("ultima_atualizacao"))

    lines.append("")
    lines.append(f"{'─' * 40}")
    lines.append("  Fonte: ReceitaWS  |  receitaws.com.br")
    lines.append(f"{'─' * 40}")

    return "\n".join(lines)


# ══════════════════════════════════════════════
#  INTERFACE GRÁFICA  — ALTERADA EM v2
# ══════════════════════════════════════════════
#
#  Estrutura de telas:
#    _frame_entrada   → visível na tela inicial
#    _frame_resultado → visível após consulta bem-sucedida
#
#  Troca de telas feita por pack/pack_forget
#  (sem destruir widgets — mantém estado e performance)

class ConsultaCNPJApp:

    # ── Paleta dark mode (NOVO em v2) ───────────
    COR_BG          = "#1e1e1e"   # fundo geral
    COR_PAINEL      = "#2a2a2a"   # painéis/cards
    COR_PAINEL2     = "#333333"   # campo de entrada
    COR_BORDA       = "#444444"   # bordas sutis
    COR_TEXTO       = "#e8e8e8"   # texto principal
    COR_SUBTEXT     = "#888888"   # texto secundário
    COR_ERRO        = "#f87171"   # vermelho claro (legível no escuro)
    COR_SUCESSO     = "#4ade80"   # verde claro
    COR_BTN_VERDE   = "#16a34a"   # botão Consultar
    COR_BTN_VERDE_H = "#15803d"   # hover botão Consultar
    COR_BTN_AZUL    = "#1d4ed8"   # botão Nova Consulta
    COR_BTN_AZUL_H  = "#1e40af"   # hover botão Nova Consulta
    COR_HEADER_BG   = "#111111"   # cabeçalho
    FONTE           = "Segoe UI"

    def __init__(self, root: tk.Tk):
        self.root = root
        self._build_window()
        self._build_tela_entrada()
        self._build_tela_resultado()
        # Começa sempre na tela de entrada
        self._mostrar_entrada()

    # ── Janela principal ─────────────────────────
    def _build_window(self):
        self.root.title("Consulta CNPJ")
        self.root.configure(bg=self.COR_BG)
        self.root.resizable(True, True)
        self.root.minsize(420, 280)
        # Tamanho da tela de entrada (compacto)
        w, h = 520, 340
        self.root.update_idletasks()
        x = (self.root.winfo_screenwidth()  - w) // 2
        y = (self.root.winfo_screenheight() - h) // 2
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    # ══════════════════════════════════════════
    #  TELA 1 — ENTRADA DO CNPJ
    # ══════════════════════════════════════════
    def _build_tela_entrada(self):
        """
        Tela inicial: cabeçalho + card centralizado com campo e botão.
        Botão "Nova Consulta" NÃO existe aqui (aparece só na tela 2).
        """
        self._frame_entrada = tk.Frame(self.root, bg=self.COR_BG)

        # Cabeçalho
        header = tk.Frame(self._frame_entrada, bg=self.COR_HEADER_BG, height=56)
        header.pack(fill="x")
        header.pack_propagate(False)
        tk.Label(
            header,
            text="🏢  Consulta CNPJ",
            font=(self.FONTE, 15, "bold"),
            bg=self.COR_HEADER_BG,
            fg=self.COR_TEXTO,
        ).pack(side="left", padx=22, pady=10)
        tk.Label(
            header,
            text="Receita Federal",
            font=(self.FONTE, 9),
            bg=self.COR_HEADER_BG,
            fg=self.COR_SUBTEXT,
        ).pack(side="right", padx=22)

        # Área central (card flutuante centralizado)
        frame_centro = tk.Frame(self._frame_entrada, bg=self.COR_BG)
        frame_centro.pack(fill="both", expand=True)

        card = tk.Frame(frame_centro, bg=self.COR_PAINEL, padx=34, pady=26)
        card.place(relx=0.5, rely=0.46, anchor="center")

        tk.Label(
            card,
            text="Digite o CNPJ para consulta",
            font=(self.FONTE, 10),
            bg=self.COR_PAINEL,
            fg=self.COR_SUBTEXT,
        ).pack(pady=(0, 12))

        # Campo CNPJ — sem máscara automática (ALTERADO v2)
        # O usuário pode digitar livremente ou colar com Ctrl+V
        # A validação ocorre apenas ao clicar em Consultar ou pressionar Enter
        self._cnpj_var = tk.StringVar()
        self._entry = tk.Entry(
            card,
            textvariable=self._cnpj_var,
            font=(self.FONTE, 17),
            bg=self.COR_PAINEL2,
            fg=self.COR_TEXTO,
            insertbackground=self.COR_TEXTO,
            relief="flat",
            bd=0,
            highlightthickness=2,
            highlightbackground=self.COR_BORDA,
            highlightcolor=self.COR_BTN_VERDE,
            width=22,
            justify="center",
        )
        self._entry.pack(ipady=10, pady=(0, 6))
        self._entry.bind("<Return>", lambda _: self._on_consultar())
        self._entry.focus_set()

        # Label de erro inline
        self._lbl_validacao = tk.Label(
            card,
            text="",
            font=(self.FONTE, 9),
            bg=self.COR_PAINEL,
            fg=self.COR_ERRO,
        )
        self._lbl_validacao.pack(pady=(0, 10))

        # Botão Consultar — verde, centralizado (ALTERADO v2)
        self._btn_consultar = self._make_button(
            card,
            text="🔍   Consultar CNPJ",
            command=self._on_consultar,
            bg=self.COR_BTN_VERDE,
            bg_hover=self.COR_BTN_VERDE_H,
            fg="white",
            width=22,
        )
        self._btn_consultar.pack(ipady=10)

        # Status + progressbar na base da tela de entrada
        frame_status = tk.Frame(frame_centro, bg=self.COR_BG)
        frame_status.pack(side="bottom", fill="x", padx=24, pady=(0, 12))
        self._lbl_status = tk.Label(
            frame_status,
            text="",
            font=(self.FONTE, 9),
            bg=self.COR_BG,
            fg=self.COR_SUBTEXT,
        )
        self._lbl_status.pack(side="left")
        self._progress = ttk.Progressbar(
            frame_status, mode="indeterminate", length=140
        )
        # Progressbar aparece apenas durante o loading

    # ══════════════════════════════════════════
    #  TELA 2 — RESULTADO
    # ══════════════════════════════════════════
    def _build_tela_resultado(self):
        """
        Tela de resultado: cabeçalho + área de texto scrollável +
        botão "Nova Consulta" (azul, centralizado) no rodapé.
        """
        self._frame_resultado = tk.Frame(self.root, bg=self.COR_BG)

        # Cabeçalho
        header = tk.Frame(self._frame_resultado, bg=self.COR_HEADER_BG, height=48)
        header.pack(fill="x")
        header.pack_propagate(False)
        tk.Label(
            header,
            text="🏢  Consulta CNPJ  —  Resultado",
            font=(self.FONTE, 12, "bold"),
            bg=self.COR_HEADER_BG,
            fg=self.COR_TEXTO,
        ).pack(side="left", padx=20, pady=8)

        # Área de texto com scrollbar
        frame_txt = tk.Frame(self._frame_resultado, bg=self.COR_BG)
        frame_txt.pack(fill="both", expand=True, padx=14, pady=(10, 6))

        self._txt_resultado = tk.Text(
            frame_txt,
            font=("Consolas", 10),
            bg=self.COR_PAINEL,
            fg=self.COR_TEXTO,
            relief="flat",
            bd=0,
            wrap="word",
            state="disabled",
            padx=14,
            pady=12,
            selectbackground=self.COR_BTN_AZUL,
            selectforeground="white",
            highlightthickness=1,
            highlightbackground=self.COR_BORDA,
            cursor="arrow",
        )
        self._txt_resultado.pack(side="left", fill="both", expand=True)

        scroll = ttk.Scrollbar(frame_txt, command=self._txt_resultado.yview)
        scroll.pack(side="right", fill="y")
        self._txt_resultado.configure(yscrollcommand=scroll.set)

        # Rodapé com botão Nova Consulta (azul, centralizado)
        frame_rodape = tk.Frame(self._frame_resultado, bg=self.COR_BG)
        frame_rodape.pack(fill="x", pady=(2, 14))

        self._btn_nova = self._make_button(
            frame_rodape,
            text="🔄   Nova Consulta",
            command=self._on_nova_consulta,
            bg=self.COR_BTN_AZUL,
            bg_hover=self.COR_BTN_AZUL_H,
            fg="white",
            width=20,
        )
        self._btn_nova.pack(ipady=9, anchor="center")

    # ── Troca de telas ───────────────────────────
    def _mostrar_entrada(self):
        """Exibe tela 1 (entrada), oculta tela 2."""
        self._frame_resultado.pack_forget()
        self._frame_entrada.pack(fill="both", expand=True)
        self.root.geometry("520x340")
        self._entry.focus_set()

    def _mostrar_resultado(self):
        """Exibe tela 2 (resultado), oculta tela 1."""
        self._frame_entrada.pack_forget()
        self._frame_resultado.pack(fill="both", expand=True)
        self.root.geometry("680x620")
        self._txt_resultado.yview_moveto(0)

    # ── Helpers visuais ──────────────────────────
    def _make_button(self, parent, text, command, bg, bg_hover, fg, width=None):
        kwargs = dict(
            text=text,
            command=command,
            font=(self.FONTE, 11, "bold"),
            bg=bg,
            fg=fg,
            activebackground=bg_hover,
            activeforeground=fg,
            relief="flat",
            cursor="hand2",
            bd=0,
            padx=18,
        )
        if width:
            kwargs["width"] = width
        btn = tk.Button(parent, **kwargs)
        btn.bind("<Enter>", lambda _: btn.config(bg=bg_hover))
        btn.bind("<Leave>", lambda _: btn.config(bg=bg))
        return btn

    def _write_resultado(self, texto: str, cor: str = None):
        self._txt_resultado.config(state="normal")
        self._txt_resultado.delete("1.0", "end")
        self._txt_resultado.config(fg=cor if cor else self.COR_TEXTO)
        self._txt_resultado.insert("1.0", texto)
        self._txt_resultado.config(state="disabled")

    def _set_status(self, msg: str, cor: str = None):
        self._lbl_status.config(text=msg, fg=cor or self.COR_SUBTEXT)

    def _set_loading(self, ativo: bool):
        if ativo:
            self._progress.pack(side="right")
            self._progress.start(10)
            self._btn_consultar.config(state="disabled")
        else:
            self._progress.stop()
            self._progress.pack_forget()
            self._btn_consultar.config(state="normal")

    # ── Eventos ──────────────────────────────────
    def _on_consultar(self):
        """
        Disparado ao clicar em Consultar ou pressionar Enter.

        CORREÇÃO v2.1:
          - Sanitização aplicada ANTES de qualquer verificação
          - Valor limpo gravado de volta no campo (remove lixo invisível
            que o usuário colou sem perceber)
          - Fluxo de validação e consulta mantido igual
        """
        # 1. Captura o valor bruto do campo
        raw = self._cnpj_var.get()

        # 2. Sanitiza — remove espaços, unicode invisível, pontuação, etc.
        digits = _sanitize_cnpj(raw)

        # 3. Atualiza o campo com o valor limpo (feedback visual ao usuário)
        #    Só altera se realmente mudou, para não mover o cursor à toa
        if raw != digits:
            self._cnpj_var.set(digits)

        if not digits:
            self._lbl_validacao.config(text="⚠  Por favor, informe um CNPJ.")
            self._entry.focus_set()
            return

        if len(digits) != 14:
            self._lbl_validacao.config(
                text=f"⚠  CNPJ incompleto ({len(digits)} de 14 dígitos)."
            )
            self._entry.focus_set()
            return

        if not _validate_cnpj(digits):
            self._lbl_validacao.config(
                text="✘  CNPJ inválido. Verifique os dígitos informados."
            )
            self._entry.focus_set()
            return

        # Tudo válido — inicia consulta em thread separada
        self._lbl_validacao.config(text="")
        self._set_loading(True)
        self._set_status("Consultando a Receita Federal…")

        threading.Thread(
            target=self._worker_consulta,
            args=(digits,),
            daemon=True,
        ).start()

    def _worker_consulta(self, cnpj_digits: str):
        """Executa em thread separada — não trava a GUI."""
        try:
            data      = _fetch_cnpj(cnpj_digits)
            resultado = _format_result(data)
            self.root.after(0, self._on_consulta_ok, resultado)
        except ApiError as e:
            self.root.after(0, self._on_consulta_erro, str(e))
        except Exception:
            self.root.after(0, self._on_consulta_erro,
                            "Erro inesperado. Tente novamente.")

    def _on_consulta_ok(self, resultado: str):
        """Chamado na thread principal após consulta bem-sucedida."""
        self._set_loading(False)
        self._set_status("")
        self._write_resultado(resultado)
        # ALTERADO v2: troca para a tela de resultado
        self._mostrar_resultado()

    def _on_consulta_erro(self, mensagem: str):
        """Chamado na thread principal após falha — permanece na tela 1."""
        self._set_loading(False)
        self._set_status("❌  Falha na consulta.", self.COR_ERRO)
        # Exibe apenas a 1ª linha do erro para não estourar o label
        self._lbl_validacao.config(text=f"❌  {mensagem.splitlines()[0]}")

    def _on_nova_consulta(self):
        """
        ALTERADO v2: volta para a tela 1 e limpa todos os campos.
        """
        self._cnpj_var.set("")
        self._lbl_validacao.config(text="")
        self._set_status("")
        self._write_resultado("")
        self._mostrar_entrada()


# ──────────────────────────────────────────────
#  ENTRY POINT
# ──────────────────────────────────────────────

def main():
    root = tk.Tk()

    # Estilos ttk adaptados para dark mode (ALTERADO v2)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(
        "Horizontal.TProgressbar",
        troughcolor="#333333",
        background="#16a34a",
        thickness=4,
    )
    style.configure(
        "Vertical.TScrollbar",
        troughcolor="#2a2a2a",
        background="#555555",
        arrowcolor="#888888",
        bordercolor="#2a2a2a",
    )
    style.map(
        "Vertical.TScrollbar",
        background=[("active", "#777777")],
    )

    ConsultaCNPJApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
