"""On-demand continuation after the prepared queue."""
import html
import json
import re
import subprocess
import time
from urllib.request import Request, urlopen

CATALOG = """query($skip:Int!, $filters:QuestionListFilterInput!) {
  problemsetQuestionList:questionList(categorySlug:"",limit:100,skip:$skip,filters:$filters) {
    total:totalNum questions:data { number:questionFrontendId slug:titleSlug
      difficulty paid:isPaidOnly status topicTags {slug} }
  }
}"""

def candidates(client, root, used, size):
    rotation = json.loads((root/'config.json').read_text())['rotation']
    slots = [r for r in rotation for _ in range(r['count'])]
    start = max((json.loads(p.read_text()).get('rotation_next', 0)
                 for p in (root/'state').glob('????-??-??.json')), default=0)
    scanned = set()
    for delta in range(len(slots)):
        position = start + delta
        block = slots[position % len(slots)]
        for tag in block['tags']:
            if tag in scanned:
                continue
            scanned.add(tag)
            offset, seen = 0, set()
            while True:
                data = client.graphql(CATALOG, {'skip':offset, 'filters':{'tags':[tag]}})['problemsetQuestionList']
                rows = data['questions']
                if not rows or any(row['slug'] in seen for row in rows):
                    if offset < data['total']:
                        raise RuntimeError('Incomplete problem catalog')
                    break
                seen.update(row['slug'] for row in rows)
                for row in sorted(rows, key=lambda r: r['difficulty'] != 'Easy'):
                    slug = row['slug']
                    if (slug in used or not re.fullmatch('[a-z0-9-]+', slug)
                            or row['paid'] is not False or row.get('status') is not None
                            or row['difficulty'] not in ('Easy', 'Medium')
                            or tag not in {t['slug'] for t in row['topicTags']}):
                        continue
                    yield dict(day=size+position+1, topic=block['topic'], number=row['number'],
                               slug=slug, difficulty=row['difficulty'], rotation_next=position+1)
                offset += len(rows)
                if offset >= data['total']:
                    break

def local_request(endpoint, payload):
    req = Request('http://127.0.0.1:11434/api/'+endpoint, json.dumps(payload).encode(),
                  {'Content-Type':'application/json'})
    with urlopen(req, timeout=480) as response:
        return json.load(response)

def generate(question):
    # No mounted files or account credentials in the model container.
    if not getattr(generate, 'ready', False):
        subprocess.run(['docker','run','-d','--name','practice-model','-p',
                        '127.0.0.1:11434:11434','ollama/ollama:0.12.6'], check=True, timeout=240)
        for _ in range(30):
            try:
                with urlopen('http://127.0.0.1:11434/api/tags', timeout=2):
                    break
            except OSError:
                time.sleep(1)
        local_request('pull', {'name':'qwen2.5-coder:7b','stream':False})
        generate.ready = True
    stub = next(s['code'] for s in question['codeSnippets'] if s['langSlug']=='cpp')
    description = html.unescape(re.sub('<[^>]*>', ' ', question['content']))
    prompt = ('Solve this algorithm problem in C++17. Return only the complete class, preserving '
              'the exact public interface. No main, headers, I/O, external calls or markdown. '
              'Provided node definitions already exist.\n'+description[:9000]+'\nRequired interface:\n'+stub)
    result = local_request('generate', {'model':'qwen2.5-coder:7b','prompt':prompt,
        'stream':False,'options':{'temperature':0,'num_ctx':6144,'num_predict':1600}})
    code = re.sub(r'^\x60{3}[^\n]*\n|\n\x60{3}$', '', result['response'].strip()).strip()
    if (result.get('done_reason') == 'length' or 'class ' not in code or not code.endswith(';')
            or re.search(r'(?m)^\s*#|\b(main|system|exec\w*|popen|fopen|fstream|ifstream|ofstream|socket|asm|fork|syscall)\b', code)):
        raise ValueError('Invalid generated class')
    return code
