"""
مُترجم الفيديو — Backend بـ Python/Flask
ضع server.py و index.html في نفس المجلد وشغّل: python server.py
"""

import os
import re
import json
import subprocess
import tempfile
import uuid
from pathlib import Path
from flask import Flask, request, jsonify, send_file, send_from_directory
from flask_cors import CORS

# ── App setup ─────────────────────────────────────────────────
# يخدم index.html من نفس مجلد server.py مباشرة
BASE_DIR = Path(__file__).parent
app = Flask(__name__, static_folder=str(BASE_DIR))
CORS(app)

UPLOAD_DIR = Path(tempfile.gettempdir()) / 'subtitle_app'
UPLOAD_DIR.mkdir(exist_ok=True)

# ── Serve frontend ────────────────────────────────────────────
@app.route('/')
def index():
    return send_from_directory(str(BASE_DIR), 'index.html')

# ── Health check ──────────────────────────────────────────────
@app.route('/api/health')
def health():
    result = subprocess.run(['ffmpeg', '-version'], capture_output=True, text=True)
    return jsonify({'status': 'ok', 'ffmpeg': result.returncode == 0})

# ── Burn subtitles into video ─────────────────────────────────
@app.route('/api/burn', methods=['POST'])
def burn_subtitles():
    if 'video' not in request.files:
        return jsonify({'error': 'لم يتم إرسال ملف الفيديو'}), 400

    video_file  = request.files['video']
    subs_json   = request.form.get('subtitles', '[]')
    style     = request.form.get('style', 'classic')
    pos_raw   = request.form.get('position', 'bottom')
    position  = pos_raw if pos_raw in ('top', 'bottom') else 'bottom'
    try:
        font_size = int(request.form.get('font_size', 28))
    except (ValueError, TypeError):
        font_size = 28

    try:
        segments = json.loads(subs_json)
    except json.JSONDecodeError:
        return jsonify({'error': 'JSON الترجمة غير صحيح'}), 400

    if not segments:
        return jsonify({'error': 'لا توجد مقاطع ترجمة'}), 400

    job_dir = UPLOAD_DIR / str(uuid.uuid4())[:8]
    job_dir.mkdir(exist_ok=True)

    orig_name  = video_file.filename or 'input.mp4'
    ext        = Path(orig_name).suffix.lower() or '.mp4'
    input_path  = job_dir / f'input{ext}'
    ass_path    = job_dir / 'subs.ass'
    output_path = job_dir / 'output.mp4'

    try:
        video_file.save(str(input_path))
        ass_path.write_text(generate_ass(segments, style, font_size, position), encoding='utf-8')

        ok, err = run_ffmpeg(input_path, ass_path, output_path)
        if not ok:
            return jsonify({'error': f'فشل FFmpeg: {err}'}), 500

        if not output_path.exists() or output_path.stat().st_size == 0:
            return jsonify({'error': 'FFmpeg لم ينتج ملفاً'}), 500

        return send_file(
            str(output_path),
            mimetype='video/mp4',
            as_attachment=True,
            download_name='video_translated.mp4'
        )
    except Exception as e:
        return jsonify({'error': str(e)}), 500


def run_ffmpeg(input_path, ass_path, output_path):
    ass_str = str(ass_path).replace('\\', '/').replace(':', '\\:')
    cmd = [
        'ffmpeg', '-i', str(input_path),
        '-vf', f"ass='{ass_str}'",
        '-c:v', 'libx264', '-preset', 'fast', '-crf', '22',
        '-c:a', 'aac', '-b:a', '192k',
        '-movflags', '+faststart',
        '-y', str(output_path)
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            lines = r.stderr.strip().split('\n')
            err = next((l for l in reversed(lines) if l.strip()), r.stderr[-300:])
            return False, err
        return True, None
    except subprocess.TimeoutExpired:
        return False, 'انتهت مهلة FFmpeg'
    except Exception as e:
        return False, str(e)


def generate_ass(segments, style, font_size, position):
    styles_map = {
        'classic': {'color':'&H00FFFFFF','outline':'2.5','shadow':'1','back':'&H00000000','bold':'1','border':'1'},
        'cinema':  {'color':'&H0000D7FF','outline':'1',  'shadow':'1','back':'&HCC000000','bold':'1','border':'3'},
        'box':     {'color':'&H00FFFFFF','outline':'0',  'shadow':'0','back':'&HCC000000','bold':'1','border':'3'},
        'minimal': {'color':'&H00FFFFFF','outline':'1',  'shadow':'0','back':'&H88000000','bold':'0','border':'3'},
        'bold':    {'color':'&H00FFFFFF','outline':'3.5','shadow':'2','back':'&H00000000','bold':'1','border':'1'},
        'karaoke': {'color':'&H0000D7FF','outline':'1',  'shadow':'0','back':'&HDD080614','bold':'1','border':'3'},
    }
    s = styles_map.get(style, styles_map['classic'])
    alignment = 8 if position == 'top' else 2
    margin_v  = 25

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,{font_size},{s['color']},&H000000FF,&H00000000,{s['back']},{s['bold']},0,0,0,100,100,0,0,{s['border']},{s['outline']},{s['shadow']},{alignment},10,10,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for seg in segments:
        text = (seg.get('trans') or seg.get('text', '')).strip()
        text = text.replace('\\', '\\\\').replace('{', '\\{').replace('\n', '\\N')
        if text:
            events.append(f"Dialogue: 0,{ass_time(seg['start'])},{ass_time(seg['end'])},Default,,0,0,0,,{text}")

    return header + '\n'.join(events) + '\n'


def ass_time(s):
    s = float(s)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    cs = int((sec % 1) * 100)
    return f'{int(h)}:{int(m):02d}:{int(sec):02d}.{cs:02d}'


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5050))
    print('=' * 50)
    print('مُترجم الفيديو — Server')
    print(f'افتح المتصفح على: http://localhost:{port}')
    print('=' * 50)
    app.run(host='0.0.0.0', port=port, debug=False)