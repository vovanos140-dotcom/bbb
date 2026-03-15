#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import sys
import json
import signal
import subprocess
import threading
import time
from pathlib import Path
from flask import Flask, render_template, request, jsonify, Response, stream_with_context, send_from_directory
from flask_cors import CORS
import queue
import atexit
import tempfile

app = Flask(__name__)
CORS(app)

# Глобальные переменные для управления процессом
current_process = None
process_lock = threading.Lock()
output_queue = queue.Queue()
scan_active = False
scan_output_dir = "results"

# Создаем директорию для результатов
os.makedirs(scan_output_dir, exist_ok=True)
os.makedirs(os.path.expanduser("~/.bbot"), exist_ok=True)

def signal_handler(sig, frame):
    """Обработчик сигналов для корректного завершения"""
    stop_scan()
    sys.exit(0)

signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)

def stop_scan():
    """Останавливает текущий скан"""
    global current_process, scan_active
    with process_lock:
        if current_process and current_process.poll() is None:
            try:
                # Отправляем SIGTERM процессу
                current_process.terminate()
                # Даем время на завершение
                time.sleep(2)
                if current_process.poll() is None:
                    # Если не завершился, убиваем принудительно
                    current_process.kill()
                current_process = None
                scan_active = False
                return True
            except Exception as e:
                print(f"Error stopping scan: {e}")
    return False

def run_bbot_scan(targets, flags, modules, scan_name, output_dir, options):
    """Запускает BBOT с параметрами и передает вывод в очередь"""
    global current_process, scan_active
    
    try:
        # Формируем команду BBOT
        cmd = ["bbot"]
        
        # Добавляем цели (поддерживаем множественные цели)
        target_list = [t.strip() for t in targets.split('\n') if t.strip()]
        if target_list:
            cmd.extend(["-t", ",".join(target_list)])
        
        # Добавляем имя скана
        if scan_name:
            cmd.extend(["-n", scan_name])
        
        # Добавляем директорию вывода
        if output_dir:
            cmd.extend(["-o", output_dir])
        
        # Добавляем флаги если есть
        if flags:
            cmd.extend(["-f", " ".join(flags)])
        
        # Добавляем модули если есть
        if modules:
            cmd.extend(["-m", " ".join(modules)])
        
        # Добавляем опции
        if options.get('strict_scope'):
            cmd.append("--strict-scope")
        if options.get('debug'):
            cmd.append("--debug")
        if options.get('verbose'):
            cmd.append("--verbose")
        if options.get('allow_deadly'):
            cmd.append("--allow-deadly")
        
        # НОВЫЕ ОПЦИИ
        if options.get('concurrency'):
            cmd.extend(["--concurrency", str(options.get('concurrency'))])
        
        if options.get('exclude_modules'):
            cmd.extend(["--exclude", options.get('exclude_modules')])
        
        if options.get('provider_config'):
            # Поддержка нескольких форматов: ключ=значение или путь к файлу
            provider_config = options.get('provider_config')
            if os.path.isfile(os.path.expanduser(provider_config)):
                cmd.extend(["--provider-config", os.path.expanduser(provider_config)])
            else:
                # Временный файл для конфигурации
                with tempfile.NamedTemporaryFile(mode='w', suffix='.yml', delete=False) as f:
                    f.write(provider_config)
                    temp_config = f.name
                cmd.extend(["--provider-config", temp_config])
        
        if options.get('deep_scan'):
            cmd.append("--deep-scan")
        
        if options.get('yes'):
            cmd.append("--yes")
        
        if options.get('rate_limit'):
            cmd.extend(["--rate-limit", str(options.get('rate_limit'))])
        
        if options.get('dns_resolver'):
            cmd.extend(["--dns-resolver", options.get('dns_resolver')])
        
        # Формат вывода JSON для парсинга
        cmd.extend(["-o", "json"])
        
        print(f"Running command: {' '.join(cmd)}")
        
        # Запускаем процесс
        with process_lock:
            current_process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                universal_newlines=True,
                bufsize=1
            )
            scan_active = True
        
        # Читаем вывод построчно
        for line in current_process.stdout:
            output_queue.put(line.strip())
        
        # Ждем завершения
        return_code = current_process.wait()
        output_queue.put(f"PROCESS_FINISHED:{return_code}")
        
    except Exception as e:
        output_queue.put(f"PROCESS_ERROR:{str(e)}")
    finally:
        with process_lock:
            current_process = None
            scan_active = False

@app.route('/')
def index():
    """Главная страница"""
    return render_template('index.html')

@app.route('/run', methods=['POST'])
def run_scan():
    """Запускает сканирование"""
    global scan_active
    
    if scan_active:
        return jsonify({"error": "Scan already running"}), 400
    
    data = request.json
    targets = data.get('targets', '')
    flags = data.get('flags', [])
    modules = data.get('modules', [])
    scan_name = data.get('name', 'bbot_scan')
    output_dir = data.get('output_dir', 'results')
    
    # Собираем все опции
    options = {
        'strict_scope': data.get('strict_scope', False),
        'debug': data.get('debug', False),
        'verbose': data.get('verbose', True),
        'allow_deadly': data.get('allow_deadly', False),
        'concurrency': data.get('concurrency'),
        'exclude_modules': data.get('exclude_modules'),
        'provider_config': data.get('provider_config'),
        'deep_scan': data.get('deep_scan', False),
        'yes': data.get('yes', False),
        'rate_limit': data.get('rate_limit'),
        'dns_resolver': data.get('dns_resolver')
    }
    
    # Фильтруем None значения
    options = {k: v for k, v in options.items() if v is not None and v != ''}
    
    # Очищаем очередь перед новым сканом
    while not output_queue.empty():
        output_queue.get()
    
    # Запускаем скан в отдельном потоке
    thread = threading.Thread(
        target=run_bbot_scan,
        args=(targets, flags, modules, scan_name, output_dir, options)
    )
    thread.daemon = True
    thread.start()
    
    return jsonify({
        "ok": True,
        "command": f"Started scan: {scan_name}",
        "targets": len([t for t in targets.split('\n') if t.strip()])
    })

@app.route('/stop', methods=['POST'])
def stop():
    """Останавливает текущий скан"""
    if stop_scan():
        return jsonify({"ok": True, "message": "Scan stopped"})
    return jsonify({"ok": False, "message": "No active scan"})

@app.route('/stream')
def stream():
    """Stream endpoint для получения вывода BBOT"""
    def generate():
        while True:
            try:
                # Получаем строку из очереди с таймаутом
                line = output_queue.get(timeout=1)
                
                # Проверяем специальные маркеры
                if line.startswith('PROCESS_FINISHED:'):
                    code = line.split(':', 1)[1]
                    yield f"data: {json.dumps({'type': 'finished', 'code': int(code)})}\n\n"
                    break
                elif line.startswith('PROCESS_ERROR:'):
                    error = line.split(':', 1)[1]
                    yield f"data: {json.dumps({'type': 'error', 'message': error})}\n\n"
                    break
                else:
                    # Пытаемся распарсить JSON
                    try:
                        json_line = json.loads(line)
                        yield f"data: {json.dumps(json_line)}\n\n"
                    except:
                        # Обычный текст
                        yield f"data: {json.dumps({'type': 'line', 'text': line})}\n\n"
                        
            except queue.Empty:
                # Проверяем, жив ли процесс
                if not scan_active:
                    break
                yield ":\n"  # keepalive
                continue
            except Exception as e:
                yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"
                break
    
    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            'Cache-Control': 'no-cache',
            'X-Accel-Buffering': 'no'
        }
    )

@app.route('/status')
def status():
    """Возвращает статус сканирования"""
    return jsonify({
        "active": scan_active,
        "pid": current_process.pid if current_process and current_process.poll() is None else None
    })

@app.route('/results/<path:filename>')
def get_result_file(filename):
    """Отдает файлы результатов"""
    return send_from_directory(scan_output_dir, filename)

@app.route('/results/list')
def list_results():
    """Список файлов результатов"""
    try:
        results_dir = Path(scan_output_dir)
        files = []
        for f in results_dir.glob('**/*'):
            if f.is_file():
                files.append({
                    'name': f.name,
                    'path': str(f.relative_to(results_dir)),
                    'size': f.stat().st_size,
                    'modified': f.stat().st_mtime
                })
        return jsonify({"ok": True, "files": files})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)})

@app.route('/secrets')
def get_secrets():
    """Возвращает содержимое secrets.yml"""
    secrets_path = os.path.expanduser("~/.bbot/secrets.yml")
    try:
        if os.path.exists(secrets_path):
            with open(secrets_path, 'r') as f:
                content = f.read()
        else:
            content = "# BBOT Secrets Configuration\n# Format: module:key:value\n# Example:\n# shodan:dnsdb:API_KEY_HERE\n"
        return jsonify({"ok": True, "content": content, "path": secrets_path})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)})

@app.route('/secrets/save', methods=['POST'])
def save_secrets():
    """Сохраняет secrets.yml"""
    secrets_path = os.path.expanduser("~/.bbot/secrets.yml")
    try:
        content = request.json.get('content', '')
        with open(secrets_path, 'w') as f:
            f.write(content)
        return jsonify({"ok": True, "message": "Secrets saved"})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)})

@app.route('/presets', methods=['GET', 'POST'])
def presets():
    """Управление пресетами сканирования"""
    presets_path = os.path.join(scan_output_dir, 'presets.json')
    
    if request.method == 'POST':
        # Сохраняем пресет
        try:
            preset = request.json
            presets = {}
            if os.path.exists(presets_path):
                with open(presets_path, 'r') as f:
                    presets = json.load(f)
            
            preset_name = preset.get('name', 'default')
            presets[preset_name] = preset
            
            with open(presets_path, 'w') as f:
                json.dump(presets, f, indent=2)
            
            return jsonify({"ok": True, "message": f"Preset '{preset_name}' saved"})
        except Exception as e:
            return jsonify({"ok": False, "error": str(e)})
    else:
        # Загружаем пресеты
        try:
            if os.path.exists(presets_path):
                with open(presets_path, 'r') as f:
                    presets = json.load(f)
                return jsonify({"ok": True, "presets": presets})
            else:
                return jsonify({"ok": True, "presets": {}})
        except Exception as e:
            return jsonify({"ok": False, "error": str(e)})

# Очистка при выходе
@atexit.register
def cleanup():
    stop_scan()
    # Удаляем временные файлы
    temp_dir = tempfile.gettempdir()
    for f in Path(temp_dir).glob('tmp*.yml'):
        try:
            f.unlink()
        except:
            pass

if __name__ == '__main__':
    print("=" * 50)
    print("BBOT Ultimate GUI - Full Control Edition")
    print("=" * 50)
    print("Starting server on http://localhost:5050")
    print("Press Ctrl+C to stop")
    print("=" * 50)
    app.run(debug=True, host='localhost', port=5050, threaded=True)