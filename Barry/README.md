# Barry — AI Operating System locale

Barry è un assistente AI **100% offline** che gira in locale su Windows 11.
Usa Ollama per l'inferenza LLM, senza API key né connessioni cloud.

## Requisiti

- **Windows 11**
- **Python 3.11+**
- **Ollama** — [https://ollama.com/download](https://ollama.com/download)
- **RAM**: 8 GB (modelli consigliati: 3B–7B quantizzati)

## Setup

### 1. Installa Ollama

Scarica e installa Ollama da [ollama.com](https://ollama.com/download).
Dopo l'installazione, avvia il servizio:

```powershell
ollama serve
```

### 2. Scarica il modello

Il modello predefinito in `config.json` è `qwen2.5:3b` (~2 GB):

```powershell
ollama pull qwen2.5:3b
```

Altri modelli leggeri compatibili:

```powershell
ollama pull phi3:mini      # 3.8B
ollama pull llama3.2:3b    # 3B
ollama pull gemma2:2b      # 2B
```

Per cambiare modello, modifica il campo `"model"` in `config.json`.

### 3. Installa le dipendenze Python

```powershell
cd C:\Users\matti\Barry
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 4. Avvia Barry

```powershell
python main.py
```

Barry si avvia in meno di 2 secondi e attende input dal terminale.

## Comandi disponibili

| Comando | Descrizione |
|---------|-------------|
| *(testo libero)* | Chiedi qualcosa a Barry |
| `/quit` | Esci dal programma |
| `/clear` | Cancella il contesto della sessione corrente |
| `/brain` | Mostra contesto, regole e ultime note salvate |
| `/rule <testo>` | Aggiunge una regola di personalità a `brain/rules.txt` |
| `/note <testo>` | Salva una nota in `brain/notes/` |
| `/context <info>` | Aggiunge informazioni a `brain/context.txt` |

## Struttura del progetto

```
Barry/
├── main.py              # Entry point
├── config.json          # Configurazione
├── requirements.txt     # Dipendenze (solo requests)
├── core/
│   ├── llm_engine.py    # Connessione Ollama
│   └── memory_manager.py # Second Brain
├── modules/
│   ├── file_ops.py      # Operazioni file sicure
│   └── scheduler.py     # Task in background
├── brain/
│   ├── notes/           # Note persistenti
│   ├── context.txt      # Contesto globale
│   └── rules.txt        # Regole di personalità
└── logs/
    └── barry.log        # Log di debug
```

## Configurazione (`config.json`)

```json
{
  "model": "qwen2.5:3b",
  "ollama_url": "http://localhost:11434",
  "brain_path": "./brain",
  "logs_path": "./logs",
  "max_context_tokens": 2048
}
```

## Risoluzione problemi

**"Ollama non raggiungibile"**
→ Avvia Ollama: `ollama serve`

**"Modello non trovato"**
→ Scarica il modello: `ollama pull qwen2.5:3b`

**Risposta lenta**
→ Usa un modello più piccolo (es. `gemma2:2b`) o riduci `max_context_tokens`

**Errori di encoding**
→ Assicurati che il terminale supporti UTF-8: `chcp 65001`

## Prossimi passi (non inclusi in questa versione)

- System tray (PyQt6)
- Input/output vocale
- Moduli aggiuntivi (file watcher, automazioni)

## Licenza

Progetto personale — uso privato.
