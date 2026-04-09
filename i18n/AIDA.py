import os
import random
import string
import requests
import configparser
import psutil
import shutil
import time
import wikipediaapi
import qrcode
import json
import sys
from PIL import Image
import pyfiglet
from bs4 import BeautifulSoup
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.prompt import Prompt
from rich.tree import Tree
from rich.live import Live
from rich.text import Text
from rich.highlighter import ReprHighlighter

try:
    import openai
except ImportError:
    openai = None

# On importe notre fichier de traductions
try:
    from AIDA_i18n import get_lang_strings
except ImportError:
    print("CRITICAL ERROR: AIDA_i18n.py file is missing.")
    input("Press Enter to exit...")
    sys.exit(1)

# --- Initialisation Globale ---
console = Console()
lang = {} # Dictionnaire pour les traductions
wiki_wiki = None # Sera initialisé après le choix de langue

# --- Fonctions de Configuration ---
APP_DATA_FOLDER_NAME = "AI Daily Assist"
def get_app_data_path(filename=""):
    try:
       
        if os.name == 'nt': # Windows
            app_data_root = os.environ.get('APPDATA', os.path.join(os.path.expanduser('~'), 'AppData', 'Roaming'))
        elif sys.platform == 'darwin': # macOS
             app_data_root = os.path.join(os.path.expanduser('~'), 'Library', 'Application Support')
        else: # Linux/Autres
             app_data_root = os.environ.get('XDG_CONFIG_HOME', os.path.join(os.path.expanduser('~'), '.config'))

        app_folder = os.path.join(app_data_root, APP_DATA_FOLDER_NAME)
        if not os.path.exists(app_folder):
            os.makedirs(app_folder)
        return os.path.join(app_folder, filename)
    except Exception as e:
        try:
            # Essayer d'écrire le log dans le dossier courant si AppData échoue
            log_path = os.path.join(os.getcwd(), "AIDA_startup_error.log")
            with open(log_path, "a") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} - Critical Error: Cannot access user data folder: {e}\n")
            print(f"Critical Error log saved to: {log_path}")
        except: pass
        print(f"Critical Error: Cannot access user data folder: {e}")
        input("Press Enter to exit...")
        sys.exit(1)


SETTINGS_FILE = get_app_data_path("settings.json")
TODO_FILE = get_app_data_path("todolist.json")
CONFIG_FILE = get_app_data_path("config.ini")

# --- Logique de Langue ---
def load_settings():
    if not os.path.exists(SETTINGS_FILE): return None
    try:
        with open(SETTINGS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f).get('language')
    except Exception: return None

def save_settings(lang_code):
    try:
        with open(SETTINGS_FILE, 'w', encoding='utf-8') as f:
            json.dump({'language': lang_code}, f, indent=4)
    except Exception as e:
        console.print(f"[red]Error saving settings: {e}[/red]")

def first_run_setup():
    print("--- Bienvenue / Welcome to AI Daily Assist ---")
    lang_code = ""
    while lang_code not in ['fr', 'en']:
        lang_code = input("Veuillez choisir votre langue / Please choose your language (fr / en): ").lower().strip()
    save_settings(lang_code)
    return lang_code

# --- Fonctions de l'Assistant ---
def load_api_keys():
    config = configparser.ConfigParser()
    if not os.path.exists(CONFIG_FILE):
        console.print(lang.get("config_not_found", "[bold red]Error: Config file not found at {path}.[/bold red]").format(path=CONFIG_FILE))
        return {}
    try:
        config.read(CONFIG_FILE)
        if 'API_KEYS' not in config:
            console.print(lang.get("config_section_missing", "[bold red]Error: [API_KEYS] section missing.[/bold red]"))
            return {}
        return config['API_KEYS']
    except Exception as e:
        console.print(f"[red]Error reading config file {CONFIG_FILE}: {e}[/red]")
        return {}

def ask_ai_suggestions(query, context_type="wiki", lang_code=None):
    """
    Propose des corrections via recherche locale (Wikipedia API) puis OpenAI.
    """
    def _local():
        try:
            # Utilisation de Wikipedia OpenSearch comme moteur de suggestion universel
            api_lang = lang_code or load_settings()
            url = f"https://{api_lang}.wikipedia.org/w/api.php"
            params = {
                "action": "opensearch",
                "search": query,
                "limit": 5,
                "namespace": 0,
                "format": "json"
            }
            headers = {'User-Agent': 'AI Daily Assist/3.2'}
            resp = requests.get(url, params=params, headers=headers, timeout=5)
            resp.raise_for_status()
            data = resp.json()
            
            # data[1] contient la liste des titres proches trouvés
            suggestions = data[1] if isinstance(data, list) and len(data) > 1 else []
            filtered = [s for s in suggestions if s.lower() != query.lower()]
            
            if filtered:
                return ", ".join(filtered[:5])
                
            # Fallback ultime sur difflib si OpenSearch ne donne rien
            import difflib
            common = ["kangourou", "éléphant", "ordinateur", "python", "exemple", "définition"]
            matches = difflib.get_close_matches(query, common, n=5, cutoff=0.6)
            return ", ".join(matches) if matches else None
        except Exception:
            return None

    # Tentative avec OpenAI si disponible et quota OK
    api_keys = load_api_keys()
    api_key = api_keys.get('open_ai_key')
    
    if openai and api_key and "YOUR_KEY" not in api_key and api_key.strip() != "":
        try:
            openai.api_key = api_key
            prompt = (
                f"The user looked for '{query}' (context: {context_type}) in '{lang_code}' but it was not found. "
                "Suggest 3 to 5 correct spellings or very similar words. "
                "Answer ONLY with a short comma-separated list."
            )
            response = openai.ChatCompletion.create(
                model="gpt-3.5-turbo",
                messages=[{"role": "system", "content": "You are a spelling correction assistant."},
                          {"role": "user", "content": prompt}],
                max_tokens=50,
                temperature=0.3,
            )
            return response.choices[0].message.get("content", "").strip()
        except Exception as e:
            pass
    return _local()


def show_help():
    table = Table(title=lang.get("help_title", "Available Commands"), style="cyan", header_style="bold magenta")
    table.add_column(lang.get("help_col_cmd", "Command (Alias)"), justify="right")
    table.add_column(lang.get("help_col_desc", "Description"))

    # Structure de base
    commands_help_structure = [
        ("help_prod_header", ["todo", "convert", "search"]),
        ("help_util_header", ["tree", "disk", "org", "sys"]),
        ("help_web_header", ["weather", "news", "ip", "shorten", "wiki", "def"]),
        ("help_create_header", ["qrcode", "ascii", "pass", "timer"]), # Retiré 'joke' par défaut
        ("help_gen_header", ["lang", "help", "q"]),
    ]

    # Ajouter la section blague seulement si en français car indispo en anglais
    current_lang_code = load_settings()
    if current_lang_code == 'fr':
        for i, (header_key, cmd_keys) in enumerate(commands_help_structure):
            if header_key == "help_create_header":
                commands_help_structure[i] = (header_key, cmd_keys + ["joke"])
                break

    for header_key, cmd_keys in commands_help_structure:
        header_text = lang.get(header_key, "")
        if header_text: table.add_row(f"[bold yellow]{header_text}[/bold yellow]", "")
        for cmd_key in cmd_keys:
            cmd_display_key = cmd_key
            if cmd_key == "joke" and current_lang_code == 'fr':
                cmd_display_key = "blg (joke)"

            cmd_text = lang.get(cmd_display_key, lang.get(cmd_key, cmd_key))
            desc_text = lang.get(f"{cmd_key}_desc", "")
            table.add_row(f"[bold green]{cmd_text}[/bold green]", desc_text)
    console.print(table)

# --- Fonctions de Productivité ---
def load_tasks():
    if not os.path.exists(TODO_FILE): return []
    try:
        with open(TODO_FILE, 'r', encoding='utf-8') as f: return json.load(f)
    except (json.JSONDecodeError, FileNotFoundError): return []
    except Exception as e: console.print(f"[red]Error loading tasks: {e}[/red]"); return[]

def save_tasks(tasks):
    try:
        with open(TODO_FILE, 'w', encoding='utf-8') as f: json.dump(tasks, f, indent=4, ensure_ascii=False)
    except Exception as e: console.print(f"[red]Error saving tasks: {e}[/red]")

def _display_task_list():
    tasks = load_tasks()
    table = Table(title=lang.get("todo_list_title", "📝 My To-Do List"), style="green", show_header=True, header_style="bold magenta")
    table.add_column(lang.get("todo_col_num", "#"), style="bold cyan", width=4)
    table.add_column(lang.get("todo_col_task", "Task"), style="white")
    if not tasks:
        table.add_row("🎉", lang.get("todo_no_tasks", "No tasks!"))
    else:
        for i, task in enumerate(tasks): table.add_row(str(i + 1), task)
    console.print(table)

def manage_todo(args):
    if args:
        tasks = load_tasks()
        action = args[0]
        if action == "add":
            if len(args) < 2: console.print(lang.get("todo_add_missing", "[red]Specify task.[/red]")); return
            task = " ".join(args[1:]); tasks.append(task); save_tasks(tasks)
            console.print(lang.get("todo_added", "[green]Task added: '{task}'[/green]").format(task=task))
        elif action == "list": _display_task_list()
        elif action == "del":
            try:
                index = int(args[1]) - 1
                if 0 <= index < len(tasks):
                    removed_task = tasks.pop(index); save_tasks(tasks)
                    console.print(lang.get("todo_removed", "[red]Task removed: '{task}'[/red]").format(task=removed_task))
                else: console.print(lang.get("todo_del_invalid", "[red]Invalid task number.[/red]"))
            except (IndexError, ValueError): console.print(lang.get("todo_del_missing", "[red]Provide valid task number.[/red]"))
        elif action == "clear":
            save_tasks([]); console.print(lang.get("todo_all_cleared", "[bold red]All tasks deleted.[/bold red]"))
        else: console.print(lang.get("todo_action_unknown", "[red]Unknown action '{action}'[/red]").format(action=action))
        return

    console.print(Panel(lang.get("todo_mode_intro", "Todo mode..."), title=lang.get("todo_mode_title", "Task Manager"), border_style="green"))
    _display_task_list()
    while True:
        try:
            entry = Prompt.ask(lang.get("todo_prompt", "\n[bold](todo) >>> [/bold]")).strip()
            if not entry: continue
            parts = entry.split(); command = parts[0].lower(); todo_args = parts[1:]
            tasks = load_tasks()
            if command in ["exit", "q", "back"]: break
            elif command == "add":
                if not todo_args: console.print(lang.get("todo_add_missing", "[red]Specify task.[/red]")); continue
                task = " ".join(todo_args); tasks.append(task); save_tasks(tasks)
                console.print(lang.get("todo_added", "[green]Task added.[/green]").format(task=task)); _display_task_list()
            elif command == "list": _display_task_list()
            elif command == "del":
                try:
                    index = int(todo_args[0]) - 1
                    if 0 <= index < len(tasks):
                        removed_task = tasks.pop(index); save_tasks(tasks)
                        console.print(lang.get("todo_removed", "[red]Task removed.[/red]").format(task=removed_task)); _display_task_list()
                    else: console.print(lang.get("todo_del_invalid", "[red]Invalid number.[/red]"))
                except (IndexError, ValueError): console.print(lang.get("todo_del_missing", "[red]Usage: del <number>[/red]"))
            elif command == "clear":
                save_tasks([]); console.print(lang.get("todo_all_cleared", "[bold red]All tasks deleted.[/bold red]")); _display_task_list()
            elif command == "help": console.print(lang.get("todo_help", "Commands: add, list, del, clear, exit"))
            else: console.print(lang.get("cmd_not_found", "[red]Unknown command.[/red]"))
        except KeyboardInterrupt: break
    console.print(lang.get("todo_exit", "[yellow]Returning to main menu.[/yellow]"))

def convert_currency():
    api_keys = load_api_keys(); api_key = api_keys.get('exchangerate_api_key')
    if not api_key or "YOUR_KEY" in api_key or "VOTRE_CLE" in api_key: console.print(lang.get("convert_no_key", "[yellow]ExchangeRate API key needed.[/yellow]")); return
    try:
        amount = float(Prompt.ask(lang.get("convert_amount", "[cyan]Amount?[/cyan]")))
        base = Prompt.ask(lang.get("convert_base", "[cyan]From (e.g., USD)?[/cyan]")).upper()
        target = Prompt.ask(lang.get("convert_target", "[cyan]To (e.g., EUR)?[/cyan]")).upper()
        url = f"https://v6.exchangerate-api.com/v6/{api_key}/latest/{base}"
        with console.status(lang.get("convert_fetching", "[yellow]Fetching rates...[/yellow]")):
            response = requests.get(url); response.raise_for_status(); data = response.json()
        if data['result'] == 'success':
            rate = data['conversion_rates'].get(target)
            if rate:
                result = amount * rate
                console.print(lang.get("convert_success", "[green]Converted.[/green]").format(amount=amount, base=base, result=result, target=target))
            else: console.print(lang.get("convert_target_not_found", "[red]Target currency not found.[/red]").format(target=target))
        else: console.print(lang.get("convert_api_error", "[red]API Error.[/red]").format(error=data.get('error-type', 'unknown')))
    except ValueError: console.print(lang.get("convert_value_error", "[red]Invalid amount.[/red]"))
    except requests.exceptions.HTTPError as err: console.print(lang.get("convert_http_error", "[red]HTTP Error.[/red]").format(status=err.response.status_code))
    except requests.exceptions.RequestException as e: console.print(lang.get("convert_conn_error", "[red]Connection error.[/red]").format(e=e))

def search_in_files():
    term = Prompt.ask(lang.get("search_prompt_term", "[cyan]Text to search?[/cyan]"))
    directory = Prompt.ask(lang.get("search_prompt_dir", "[cyan]Directory?[/cyan]"), default=".")
    if not os.path.isdir(directory): console.print(lang.get("search_dir_not_found", "[red]Directory not found.[/red]").format(dir=directory)); return
    highlighter = ReprHighlighter(); count = 0
    with console.status(lang.get("search_searching", "[yellow]Searching...[/yellow]").format(term=term)):
        for root, dirs, files in os.walk(directory):
            # Ignorer les dossiers typiques qui posent problème ou sont inutiles
            dirs[:] = [d for d in dirs if d not in ['.git', '__pycache__', 'build', 'dist', 'venv', '.venv', 'node_modules']]
            for file in files:
                try:
                    path = os.path.join(root, file)
                    if not any(file.lower().endswith(ext) for ext in ['.txt', '.py', '.md', '.json', '.html', '.css', '.js', '.log', '.csv', '.xml', '.ini', '.cfg']):
                         continue
                    if os.path.getsize(path) > 5 * 1024 * 1024: continue # Limite de 5MB
                    with open(path, 'r', encoding='utf-8', errors='ignore') as f:
                        for line_num, line in enumerate(f, 1):
                            if term in line:
                                if count == 0: console.print(lang.get("search_results_header", "--- Results ---"))
                                console.print(f"📄 [blue]{path}[/blue]:[yellow]{line_num}[/yellow]")
                                console.print(highlighter(line.strip())); count += 1
                except (IOError, OSError, UnicodeDecodeError): continue
                except Exception as e: console.print(f"[orange]Skipping {path}: {e}[/orange]"); continue
    if count == 0: console.print(lang.get("search_no_results", "[yellow]No results found.[/yellow]"))

# --- Utilitaires ---
def show_tree():
    path_str = Prompt.ask(lang.get("tree_prompt", "[cyan]Path?[/cyan]"), default=".")
    if not os.path.isdir(path_str): console.print(lang.get("tree_error_not_dir", "[red]Not a directory.[/red]").format(path=path_str)); return
    tree = Tree(f"📁 [bold blue]{os.path.abspath(path_str)}[/bold blue]")
    try:
        items = sorted(os.listdir(path_str))
        count = 0
        for item in items:
            if count >= 100: # Limiter l'affichage pour éviter la surcharge
                tree.add("[grey50]... (too many items) ...[/grey50]")
                break
            full_path = os.path.join(path_str, item)
            try: # Ajouter une gestion d'erreur pour les accès refusés
                if os.path.isdir(full_path): tree.add(f"📁 [blue]{item}[/blue]")
                else: tree.add(f"📄 [green]{item}[/green]")
                count += 1
            except PermissionError:
                tree.add(f"🚫 [red]{item} (Access Denied)[/red]")
            except Exception as e:
                tree.add(f"❓ [orange]{item} (Error: {e})[/orange]")

    except Exception as e: console.print(lang.get("tree_error_generic", "[red]Error.[/red]").format(e=e))
    console.print(tree)

def show_disk_usage():
    table = Table(title=lang.get("disk_title", "Disk Usage"), style="yellow", header_style="bold blue")
    table.add_column(lang.get("disk_col_device", "Device")); table.add_column(lang.get("disk_col_total", "Total"), justify="right")
    table.add_column(lang.get("disk_col_used", "Used"), justify="right"); table.add_column(lang.get("disk_col_free", "Free"), justify="right"); table.add_column(lang.get("disk_col_percent", "%"), justify="center")
    processed_mountpoints = set() # Pour éviter les doublons
    for part in psutil.disk_partitions(all=False): # all=False pour éviter les doublons/virtuels
        mountpoint = part.mountpoint
        if mountpoint in processed_mountpoints: continue
        try:
            usage = psutil.disk_usage(mountpoint)
            unit, unit_label = (1024**4, "TB") if usage.total > 1024**4 else (1024**3, "GB")
            total = f"{usage.total / unit:.2f} {unit_label}"; used = f"{usage.used / unit:.2f} {unit_label}"
            free = f"{usage.free / unit:.2f} {unit_label}"
            percent_val = usage.percent
            percent = f"[bold {'red' if percent_val > 85 else 'green'}]{percent_val}%[/bold {'red' if percent_val > 85 else 'green'}]"
            table.add_row(mountpoint, total, used, free, percent)
            processed_mountpoints.add(mountpoint)
        except (PermissionError, FileNotFoundError, OSError) as e:
            if not isinstance(e, PermissionError) and not isinstance(e, FileNotFoundError):
                 console.print(f"[orange]Skipping {mountpoint}: {e}[/orange]")
            continue
    console.print(table)


def organize_files():
    path = Prompt.ask(lang.get("org_prompt", "[cyan]Path to organize?[/cyan]"))
    if not os.path.isdir(path): console.print(lang.get("org_error_not_dir", "[red]Not a directory.[/red]").format(path=path)); return
    counter = 0
    errors = 0
    with console.status(lang.get("org_status", "[green]Organizing...[/green]")):
        for filename in os.listdir(path):
            src_path = os.path.join(path, filename)
            if os.path.isfile(src_path):
                extension = filename.split('.')[-1].lower() if '.' in filename else 'no_extension'
                # Éviter de déplacer les scripts de l'application elle-même ou les logs
                if filename.startswith("AIDA") or filename.endswith(".py") or filename.endswith(".log") or extension == 'exe':
                    continue
                dest_dir = os.path.join(path, extension)
                if not os.path.exists(dest_dir):
                    try: os.makedirs(dest_dir)
                    except OSError as e: console.print(f"[red]Error creating dir {dest_dir}: {e}[/red]"); errors += 1; continue
                dest_path = os.path.join(dest_dir, filename)
                try:
                    shutil.move(src_path, dest_path); counter += 1
                except Exception as e: console.print(f"[red]Error moving {filename}: {e}[/red]"); errors += 1
    if errors > 0:
         console.print(f"[orange]Completed with {errors} errors.[/orange]")
    console.print(lang.get("org_success", "[green]Organized {count} files.[/green]").format(count=counter, path=path))

def show_system_info():
    try:
        cpu = psutil.cpu_percent(interval=1); ram = psutil.virtual_memory().percent
        console.print(lang.get("sys_info", "CPU: {cpu}% | RAM: {ram}%").format(cpu=cpu, ram=ram))
    except Exception as e: console.print(f"[red]Error getting system info: {e}[/red]")

# --- Outils Web ---
def get_weather():
    api_keys = load_api_keys(); api_key = api_keys.get('weatherapi_key')
    if not api_key or "YOUR_KEY" in api_key or "VOTRE_CLE" in api_key: console.print(lang.get("weather_error_key", "[yellow]Weather key missing.[/yellow]")); return
    api_lang_code = load_settings()
    ville = Prompt.ask(lang.get("weather_prompt", "[cyan]City?[/cyan]"))
    url = f"http://api.weatherapi.com/v1/current.json?key={api_key}&q={ville}&lang={api_lang_code}"
    try:
        with console.status(lang.get("weather_fetching", "[yellow]Fetching weather...[/yellow]")):
            response = requests.get(url); response.raise_for_status(); data = response.json()
        panel_content = (f"[bold]{lang.get('weather_for', 'Weather for')} {data['location']['name']}, {data['location']['country']}[/bold]\n"
                         f"{lang.get('weather_condition', 'Condition')}: [yellow]{data['current']['condition']['text']}[/yellow]\n"
                         f"{lang.get('weather_temp', 'Temp')}: [bold bright_magenta]{data['current']['temp_c']}°C[/bold bright_magenta] ({lang.get('weather_feels', 'Feels')}: {data['current']['feelslike_c']}°C)\n"
                         f"{lang.get('weather_humidity', 'Humidity')}: {data['current']['humidity']}% | {lang.get('weather_wind', 'Wind')}: {data['current']['wind_kph']} kph")
        console.print(Panel(panel_content, title=lang.get("weather_title", "Weather"), border_style="blue"))
    except requests.exceptions.HTTPError as err:
         if err.response.status_code in [401, 403]: console.print(lang.get("weather_error_http_key", "[red]Invalid key.[/red]"))
         elif err.response.status_code == 400: console.print(lang.get("weather_error_http_city", "[red]City not found.[/red]").format(city=ville))
         else: console.print(lang.get("weather_error_http_generic", "[red]HTTP Error.[/red]").format(err=err))
    except requests.exceptions.RequestException as e: console.print(lang.get("weather_conn_error", "[red]Connection error.[/red]").format(e=e))

def get_news():
    api_keys = load_api_keys(); api_key = api_keys.get('gnews_api_key')
    if not api_key or "YOUR_KEY" in api_key or "VOTRE_CLE" in api_key: console.print(lang.get("news_error_key", "[yellow]GNews key needed.[/yellow]")); return
    current_lang_code = load_settings(); api_lang = current_lang_code; api_country = 'fr' if current_lang_code == 'fr' else 'us'
    categories_map = {
        "1": (lang.get("news_cat_general", "General"), "general"), "2": (lang.get("news_cat_world", "World"), "world"),
        "3": (lang.get("news_cat_nation", "Nation"), "nation"), "4": (lang.get("news_cat_business", "Business"), "business"),
        "5": (lang.get("news_cat_tech", "Technology"), "technology"), "6": (lang.get("news_cat_entertainment", "Entertainment"), "entertainment"),
        "7": (lang.get("news_cat_sports", "Sports"), "sports"), "8": (lang.get("news_cat_science", "Science"), "science"),
        "9": (lang.get("news_cat_health", "Health"), "health"),
    }
    console.print(lang.get("news_prompt_category", "\nChoose category:"))
    for key, (label, _) in categories_map.items(): console.print(f"  [cyan]{key}[/cyan] - {label}")
    cat_choice = Prompt.ask(lang.get("news_prompt_choice", "Choice?"), choices=categories_map.keys(), default="1"); topic = categories_map[cat_choice][1]
    keyword = Prompt.ask(lang.get("news_prompt_keyword", "Keyword?"), default="").strip()
    url = f"https://gnews.io/api/v4/top-headlines?lang={api_lang}&country={api_country}&topic={topic}&token={api_key}"
    if keyword: url += f"&q={keyword}"
    try:
        with console.status(lang.get("news_fetching", "[green]Fetching news...[/green]")):
            response = requests.get(url); response.raise_for_status(); data = response.json()
        if not data.get("articles"): console.print(lang.get("news_no_articles", "[yellow]No articles found.[/yellow]")); return
        table_title = lang.get("news_title", "News").format(category=categories_map[cat_choice][0], keyword=keyword)
        table = Table(title=table_title, style="yellow")
        table.add_column(lang.get("news_col_num", "#")); table.add_column(lang.get("news_col_title", "Title")); table.add_column(lang.get("news_col_source", "Source"))
        for i, article in enumerate(data["articles"][:10]): table.add_row(str(i + 1), article['title'], article['source']['name'])
        console.print(table)
    except requests.exceptions.HTTPError as err:
         if err.response.status_code in [401, 403]: console.print(lang.get("news_error_http_key", "[red]Invalid key.[/red]"))
         else: console.print(lang.get("news_error_http_generic", "[red]HTTP Error.[/red]").format(err=err))
    except requests.exceptions.RequestException as e: console.print(lang.get("news_conn_error", "[red]Connection error.[/red]").format(e=e))

def show_my_ip():
    try:
        ip = requests.get('https://api.ipify.org', timeout=5).text
        console.print(lang.get("ip_success", "Your IP: {ip}").format(ip=ip))
    except requests.exceptions.RequestException: console.print(lang.get("ip_fetching_error", "[red]Could not get IP.[/red]"))

def shorten_url():
    long_url = Prompt.ask(lang.get("shorten_prompt", "[cyan]URL to shorten?[/cyan]"))
    if not long_url.startswith(('http://', 'https://')): console.print(lang.get("shorten_error_invalid", "[red]Invalid URL.[/red]")); return
    try:
        response = requests.get(f"http://tinyurl.com/api-create.php?url={long_url}"); response.raise_for_status()
        console.print(lang.get("shorten_success", "Shortened: {url}").format(url=response.text))
    except requests.exceptions.RequestException as e: console.print(lang.get("shorten_error_generic", "[red]Could not shorten.[/red]").format(e=e))

def get_wiki_summary():
    if not wiki_wiki: console.print("[red]Wikipedia module not initialized properly.[/red]"); return
    topic = Prompt.ask(lang.get("wiki_prompt", "[cyan]Wikipedia topic?[/cyan]"))
    with console.status(lang.get("wiki_fetching", "Searching...").format(topic=topic)):
         try: page = wiki_wiki.page(topic)
         except Exception as e: console.print(f"[red]Wikipedia search error: {e}[/red]"); return
    if not page.exists():
        console.print(lang.get("wiki_not_found", "Not found.").format(topic=topic))
        suggestion = ask_ai_suggestions(topic, "wiki", load_settings())
        if suggestion:
            console.print(lang.get("wiki_suggestion", "Did you mean: {suggestions}?").format(suggestions=suggestion))
            options = [s.strip() for s in suggestion.split(",") if s.strip()]
            if options:
                for idx, opt in enumerate(options, start=1):
                    console.print(f"  {idx}. {opt}")
                choice = Prompt.ask(lang.get("wiki_choice_prompt", "Select suggestion number or press Enter to cancel"),
                                    choices=[str(i) for i in range(1, len(options)+1)], default="")
                if choice:
                    selected = options[int(choice)-1]
                    try:
                        sel_page = wiki_wiki.page(selected)
                        if sel_page.exists():
                            panel_content = f"[bold]{sel_page.title}[/bold]\n\n{sel_page.summary[0:500]}..."
                            console.print(Panel(panel_content, title=lang.get("wiki_title", "Wikipedia Summary"), border_style="yellow", subtitle=f"[link={sel_page.fullurl}]{lang.get('wiki_read_more', 'Read more')}[/link]"))
                        else:
                            console.print(lang.get("wiki_not_found", "Not found.").format(topic=selected))
                    except Exception as e:
                        console.print(f"[red]Wikipedia search error: {e}[/red]")
        return
    panel_content = f"[bold]{page.title}[/bold]\n\n{page.summary[0:500]}..."
    console.print(Panel(panel_content, title=lang.get("wiki_title", "Wikipedia Summary"), border_style="yellow", subtitle=f"[link={page.fullurl}]{lang.get('wiki_read_more', 'Read more')}[/link]"))

def get_definition():
    word = Prompt.ask(lang.get("def_prompt", "[cyan]Word to define?[/cyan]"))
    current_lang_code = load_settings()
    api_lang = current_lang_code

    def fetch_and_display(target_word):
        """Sous-fonction pour encapsuler la logique de récupération et d'affichage."""
        success = False
        if api_lang == 'fr':
            url = f"https://www.larousse.fr/dictionnaires/francais/{target_word}"
            try:
                with console.status(lang.get("def_fetching", "Searching...").format(word=target_word)):
                    response = requests.get(url, timeout=10)
                    response.raise_for_status()
                    soup = BeautifulSoup(response.content, 'html.parser')
                
                definition_div = soup.find('ul', {'class': 'Definitions'})
                if definition_div:
                    definitions_content = []
                    items = definition_div.find_all('li', class_='DivisionDefinition')
                    for count, definition in enumerate(items[:3]):
                        for tag in definition.find_all(True, class_=['numDef', 'LibelleSynonyme', 'Synonymes', 'lien', 'Referentiel']):
                            tag.decompose()
                        
                        example_tag = definition.find('span', class_='ExempleDefinition')
                        example_text = example_tag.get_text(strip=True) if example_tag else ""
                        if example_tag: 
                            example_tag.decompose()
                            
                        definition_text = definition.get_text(separator=' ', strip=True)
                        if definition_text:
                            definitions_content.append(f"[bold green]{count+1}.[/bold green] {definition_text}")
                            if example_text:
                                definitions_content.append(f"   [italic red]{lang.get('def_example', 'Example')}: {example_text}[/italic red]")
                    
                    if len(items) > 3:
                        definitions_content.append(f"[yellow]{lang.get('def_more', '...and {count} more.').format(count=len(items)-3)}[/yellow]")
                    
                    console.print(Panel("\n".join(definitions_content), 
                                        title=lang.get("def_title", "Definitions").format(word=target_word), 
                                        border_style="magenta", 
                                        subtitle=f"[link={url}]{lang.get('wiki_read_more', 'Read more')}[/link]"))
                    success = True
            except Exception:
                success = False
        else: 
            url = f"https://api.dictionaryapi.dev/api/v2/entries/en/{target_word}"
            try:
                with console.status(lang.get("def_fetching", "Searching...").format(word=target_word)):
                    response = requests.get(url, timeout=10)
                    response.raise_for_status()
                    data = response.json()[0]
                
                definitions_content = []
                for meaning in data['meanings']:
                    definitions_content.append(f"\n[bold yellow]({meaning['partOfSpeech']})[/bold yellow]")
                    for count, definition in enumerate(meaning['definitions'][:3]):
                        definitions_content.append(f"[bold green]{count+1}.[/bold green] {definition['definition']}")
                        if 'example' in definition:
                            definitions_content.append(f"   [italic red]{lang.get('def_example', 'Example')}: {definition['example']}[/italic red]")
                
                console.print(Panel("\n".join(definitions_content), 
                                    title=lang.get("def_title", "Definitions").format(word=target_word), 
                                    border_style="magenta"))
                success = True
            except Exception:
                success = False
        return success

    if not fetch_and_display(word):
        # Si échec, on demande à l'IA
        console.print(lang.get("def_not_found", "Not found.").format(word=word))
        suggestion = ask_ai_suggestions(word, "definition", api_lang)
        
        if suggestion:
            console.print(lang.get("def_suggestion", "Did you mean: {suggestions}?").format(suggestions=suggestion))
            options = [s.strip() for s in suggestion.split(",") if s.strip()]
            
            if options:
                for idx, opt in enumerate(options, start=1):
                    console.print(f"  {idx}. {opt}")
                
                choice = Prompt.ask(
                    lang.get("def_choice_prompt", "Select suggestion number or press Enter to cancel"),
                    choices=[str(i) for i in range(1, len(options) + 1)],
                    default=""
                )
                
                if choice:
                    selected_word = options[int(choice) - 1]
                    fetch_and_display(selected_word)

# --- Outils Créatifs ---
def generate_qrcode():
    data = Prompt.ask(lang.get("qrcode_prompt_data", "[cyan]Data for QR Code?[/cyan]"))
    filename = Prompt.ask(lang.get("qrcode_prompt_filename", "[cyan]Filename?[/cyan]"), default="qrcode")
    try:
        qr = qrcode.QRCode(version=1, error_correction=qrcode.constants.ERROR_CORRECT_L, box_size=10, border=4)
        qr.add_data(data); qr.make(fit=True); img = qr.make_image(fill_color="black", back_color="white")
        # Sauvegarder dans le dossier utilisateur pour éviter les problèmes de permission
        save_path = os.path.join(os.path.expanduser('~'), f"{filename}.png")
        img.save(save_path)
        console.print(lang.get("qrcode_success", "[green]QR Code saved.[/green]").format(filename=save_path))
    except Exception as e: console.print(f"[red]Error generating QR Code: {e}[/red]")

def generate_ascii_art():
    text = Prompt.ask(lang.get("ascii_prompt_text", "[cyan]Text to convert?[/cyan]"))
    font = Prompt.ask(lang.get("ascii_prompt_font", "[cyan]Font?[/cyan]"), default="standard")
    try:
        ascii_art = pyfiglet.figlet_format(text, font=font)
        console.print(f"[bold magenta]{ascii_art}[/bold magenta]")
    except pyfiglet.FontNotFound: console.print(lang.get("ascii_error_font", "[red]Font not found.[/red]").format(font=font))
    except Exception as e: console.print(f"[red]Error generating ASCII art: {e}[/red]")

def generate_password():
    try:
        length = int(Prompt.ask(lang.get("pass_prompt", "[cyan]Password length?[/cyan]"), default="16"))
        if length <= 0: raise ValueError("Length must be positive")
        chars = string.ascii_letters + string.digits + string.punctuation
        password = ''.join(random.choice(chars) for _ in range(length))
        console.print(lang.get("pass_success", "Password: {password}").format(password=password))
    except ValueError: console.print(lang.get("pass_error_value", "[red]Invalid number.[/red]"))

def start_timer():
    try:
        seconds = int(Prompt.ask(lang.get("timer_prompt", "[cyan]Duration in seconds?[/cyan]")))
        if seconds <= 0: raise ValueError("Duration must be positive")
        with Live(console=console, screen=False, auto_refresh=False) as live:
            for s in range(seconds, -1, -1):
                plural = 's' if s != 1 else '' # Gère le pluriel correctement
                remaining_time = Text(lang.get("timer_display", "Time left: {s} second{plural}").format(s=s, plural=plural), justify="center", style="bold green")
                live.update(Panel(remaining_time, title=lang.get("timer_title", "Timer")), refresh=True); time.sleep(1)
        console.print(lang.get("timer_done", "[yellow]Time is up![/yellow]"))
    except ValueError: console.print(lang.get("timer_error_value", "[red]Invalid number.[/red]"))

def tell_joke_fr():
    if load_settings() != 'fr':
        console.print(lang.get("joke_only_fr", "[yellow]La commande blague n'est disponible qu'en français.[/yellow]"))
        return

    api_keys = load_api_keys()
    api_key = api_keys.get('blagues_api_key')
    if not api_key or "YOUR_KEY" in api_key or "VOTRE_CLE" in api_key:
        console.print(lang.get("joke_no_key", "[yellow]Joke API key missing.[/yellow]"))
        console.print(lang.get("joke_fallback_msg", "Fallback joke:"))
        console.print(lang.get("joke_fallback_joke", "Why don't scientists trust atoms?..."))
        return

    themes_map = {
        "1": (lang.get("joke_theme_general", "Général"), "global"),
        "2": (lang.get("joke_theme_dev", "Développeur"), "dev"),
        "3": (lang.get("joke_theme_blondes", "Blond"), "blondes"),
        "4": (lang.get("joke_theme_beauf", "Beauf"), "beauf"),
        "5": (lang.get("joke_theme_dark", "Humour noir"), "dark"),
    }
    console.print(lang.get("joke_prompt_theme", "\nChoose category:"))
    for key, (label, _) in themes_map.items(): console.print(f"  [cyan]{key}[/cyan] - {label}")

    theme_choice = Prompt.ask(lang.get("joke_prompt_choice", "Choice?"), choices=themes_map.keys(), default="1"); category = themes_map[theme_choice][1]
    url = f"https://www.blagues-api.fr/api/type/{category}/random"; headers = {'Authorization': f'Bearer {api_key}'}
    try:
        with console.status(lang.get("joke_fetching", "[yellow]Finding joke...[/yellow]")):
            response = requests.get(url, headers=headers); response.raise_for_status(); data = response.json()
        joke = data['joke']; answer = data['answer']
        console.print(Panel(f"[italic cyan]{joke}[/italic cyan]", title=lang.get("joke_q_title", "Joke..."), border_style="blue"))
        Prompt.ask(lang.get("joke_prompt_answer", "Press Enter..."))
        console.print(Panel(f"[bold green]{answer}[/bold green]", title=lang.get("joke_a_title", "Punchline!"), border_style="green"))
    except requests.exceptions.HTTPError as err:
         if err.response.status_code in [401, 403]: console.print(lang.get("joke_error_key", "[red]Invalid key.[/red]"))
         else: console.print(lang.get("joke_http_error", "[red]HTTP Error.[/red]").format(err=err))
    except requests.exceptions.RequestException as e: console.print(lang.get("joke_conn_error", "[red]Connection error.[/red]").format(e=e))

# --- Commande `lang` spéciale ---
def handle_lang_command(args, commands=None, aliases=None):
    global lang, wiki_wiki
    if not args or args[0] not in ['fr', 'en']:
        console.print(lang.get("lang_usage", "[yellow]Usage: lang <fr|en>[/yellow]"))
        return
    new_lang = args[0].lower()
    current_lang = load_settings()
    if new_lang == current_lang:
        console.print(lang.get("lang_already_set", "[cyan]Language already set.[/cyan]"))
        return

    temp_lang = get_lang_strings(new_lang)
    if not temp_lang:
        console.print(f"[red]Error loading '{new_lang}' language strings. Check AIDA_i18n.py.[/red]")
        return

    save_settings(new_lang)
    lang = temp_lang
    try:
        wiki_wiki = wikipediaapi.Wikipedia('MonAssistantTerminal/1.0', new_lang)
        console.print(lang.get("lang_changed", "[green]Language changed. Restart needed.[/green]").format(lang=new_lang))
        console.print(Panel(lang.get("welcome_title", "Welcome"), border_style="green"))
    except Exception as e:
        console.print(lang.get("lang_error_wiki", "Wiki init error").format(lang_code=new_lang, e=e))
        wiki_wiki = None
        save_settings(current_lang)
        lang = get_lang_strings(current_lang)
        return

    if isinstance(commands, dict) and isinstance(aliases, dict):
        new_commands, new_aliases = build_commands_and_aliases(new_lang)
        commands.clear(); commands.update(new_commands)
        aliases.clear(); aliases.update(new_aliases)

# --- Construire les commandes / alias selon la langue ---
def build_commands_and_aliases(lang_code):
    """Retourne (commands, aliases) configurés selon lang_code."""
    commands = {
        "todo": manage_todo, "convert": convert_currency, "search": search_in_files,
        "tree": show_tree, "disk": show_disk_usage, "org": organize_files, "sys": show_system_info,
        "weather": get_weather, "news": get_news, "ip": show_my_ip, "shorten": shorten_url,
        "wiki": get_wiki_summary, "def": get_definition, "qrcode": generate_qrcode, "ascii": generate_ascii_art,
        "pass": generate_password, "timer": start_timer,
        "lang": handle_lang_command, "help": show_help,
    }
    aliases = { "q": "q", "quit": "q", "exit": "q", "url": "shorten", "mdp": "pass" }

    # Ajouter la commande blague UNIQUEMENT si la langue est FR
    if lang_code == 'fr':
        commands["blg"] = tell_joke_fr
        aliases["joke"] = "blg"
    return commands, aliases

# --- Logique Principale ---
def process_command(command_line: str, commands: dict, aliases: dict):
    if not command_line: return True
    parts = command_line.lower().strip().split(); command_base = parts[0]; args = parts[1:]
    resolved_command = aliases.get(command_base, command_base)
    if resolved_command in ["q", "quit", "exit"]:
        console.print(lang.get("goodbye", "[blue]Goodbye![/blue]")); time.sleep(0.5); return False
    elif resolved_command in commands:
        try:
            if resolved_command == "todo":
                commands[resolved_command](args)
            elif resolved_command == "lang":
                commands[resolved_command](args, commands, aliases)
            else:
                commands[resolved_command]()
        except Exception as e: console.print(lang.get("error_occurred", "[red]Error in command '{cmd}': {e}[/red]").format(cmd=resolved_command, e=e))
    else: console.print(lang.get("cmd_not_found", "[red]Command not recognized.[/red]"))
    return True

def main():
    global lang, wiki_wiki

    lang_code = load_settings()
    if lang_code is None:
        try: lang_code = first_run_setup()
        except RuntimeError as e:
            print(f"CRITICAL ERROR: {e}\nCould not get user input for language selection.")
            print("Ensure the application is run from a console or terminal.")
            input("Press Enter to exit...")
            sys.exit(1)

    lang = get_lang_strings(lang_code)
    if not lang:
        print(f"CRITICAL ERROR: Cannot load language strings for '{lang_code}'. Check AIDA_i18n.py.")
        input(get_lang_strings('en').get("press_enter_exit", "Press Enter to exit..."))
        sys.exit(1)

    try:
        wiki_wiki = wikipediaapi.Wikipedia('MonAssistantTerminal/1.0', lang_code)
    except Exception as e:
        console.print(lang.get("lang_error_wiki", "Wiki init error").format(lang_code=lang_code, e=e))
        wiki_wiki = None

    console.print(Panel(lang.get("welcome_title", "Welcome"), border_style="green"))
    console.print(lang.get("welcome_subtitle", "Type 'help' for commands."))

    commands, aliases = build_commands_and_aliases(lang_code)

    running = True
    while running:
        try:
            user_input = Prompt.ask(lang.get("prompt", ">>>"))
            running = process_command(user_input, commands, aliases)
        except (EOFError, KeyboardInterrupt):
            console.print(lang.get("forced_shutdown", "Forced shutdown...")); running = False
        except Exception as e:
            console.print(lang.get("unexpected_error", "UNEXPECTED ERROR: {e}").format(e=e))
            console.print(lang.get("attempting_continue", "Attempting to continue..."))

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"A fatal error occurred outside the main loop: {e}")
        try:
             app_data_path = get_app_data_path("AIDA_fatal_error.log")
             with open(app_data_path, "a", encoding='utf-8') as f:
                 f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} - Fatal error: {e}\n")
                 import traceback
                 traceback.print_exc(file=f)
             print(f"Error details logged to: {app_data_path}")
        except: print("Could not write error details to log file.")
        input("Press Enter to exit...")