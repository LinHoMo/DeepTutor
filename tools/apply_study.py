"""Install the reading and practice UI into the writable DeepTutor 1.7.7 cache."""

import hashlib
from pathlib import Path
import re
import subprocess


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise RuntimeError(f'Unexpected DeepTutor Web 1.7.7 hook: {old}')
    return source.replace(old, new)


def reader(source):
    source = replace_once(source, 'docSlot:m,notice:p,materialReady:h',
                          'docSlot:m,studyAction:dtStudy,notice:p,materialReady:h')
    buttons = '(0,r.jsx)(e3,{disabled:!h}),(0,r.jsx)(e6,'
    source = replace_once(source, buttons, 'dtStudy,' + buttons)
    # Reuse the reader's existing source navigation callback.
    before = 'onClose:()=>eQ(!1),onNavigate:'
    after = '}),eY.showNavigatorHandle'
    navigate = source.split(before, 1)[1].split(after, 1)[0]
    if len(navigate) > 300 or 'es({locator:e})' not in navigate:
        raise RuntimeError('Unexpected reading navigation callback')
    action = ('studyAction:tk&&q&&(0,r.jsx)(DT.ChapterStudy,{'
              'materialId:q.material.material_id,locator:F,navigate:' + navigate + '},q.material.material_id),')
    anchor = 'docSlot:ew,notice:M,materialReady:tk'
    return replace_once(source, anchor, action + anchor)


def book(source):
    keys = 'if(e.metaKey||e.ctrlKey||e.altKey)return;let t=e.target;'
    source = replace_once(source, keys, 'if(document.querySelector("dialog[open]"))return;' + keys)
    anchor = 'className:"flex shrink-0 items-center gap-2",children:[!G&&'
    return replace_once(source, anchor, anchor.replace('!G&&', '(0,a.jsx)(DT.BookStudy,{page:e,onNavigate:S}),!G&&'))


def practice(source):
    anchor = 'workspaceId:o[x].content_workspace_id,onBusy:f,'
    source = replace_once(source, anchor, anchor + '''onPracticed:questionId=>{
        const upcoming=o.findIndex((item,index)=>index>x && item.id===questionId &&
          item.content_workspace_id===o[x].content_workspace_id);
        if(upcoming<0) return;
        l(items=>items.filter((_,index)=>index!==upcoming));
        g(count=>count+1);
    },''')
    anchor = 'function eN({id:e,workspaceId:t,onSaved:r,onSkip:n,onBusy:o}){'
    source = replace_once(source, anchor, anchor.replace('onSaved:r', 'onSaved:r,onPracticed:dtPracticed') +
                          'const [dtReview,dtSetReview]=s.useState(null);')
    reset = 'function(){u(null),x(""),h(!1),b(null),j(""),k(!1),_.current=null,S(e=>e+1)}'
    reload_question = reset.replace('u(null)', 'dtSetReview(null),u(null)')
    source = replace_once(source, reset, reload_question)
    verdict = 'children:null===g?l("Compare your answer with the reference")'
    source = replace_once(source, verdict, verdict.replace(
        'null===g?', 'dtReview?(dtReview.correct?"原题已订正":"请再次订正原题"):null===g?'))
    anchor = 'content:R.explanation})})]})]}),null!==g?'
    action = '''(0,a.jsx)(DT.Followup,{
        entryId:e, Markdown:M.default,
        request:body=>ec("/questions/"+e+"/followup",body?eu(body):void 0,t),
        onConflict:''' + reload_question + ''',
        onBusy:saving=>{v(saving);o(saving)},
        onChange:(questionId,result)=>{
            if(questionId===e) dtSetReview({due:result.review_due_at,correct:result.correct});
            else {
                dtPracticed(questionId);
                const due=result.progress.due_at;
                if(due && result.progress.reason==="waiting") dtSetReview(current=>current && {...current,due});
            }
        }
    }),dtReview?(0,a.jsx)("button",{type:"button",disabled:f,
        className:"rounded-xl bg-primary px-5 py-2.5 text-primary-foreground",
        onClick:()=>r(dtReview.due,dtReview.correct?"good":"again"),children:"下一题"}):'''
    return replace_once(source, anchor, anchor.replace('null!==g?', action + 'null!==g?'))


BUNDLES = {
    '7764-7bd868e345e402d0.js': ('4667', 'n', 'chapter_study.js', reader),
    '5305-34dc3adf5ee20756.js': ('83947', 'r', 'chapter_study.js', book),
    '4551-eb618078d28429e9.js': ('82589', 'r', 'practice_followup.js', practice),
}


def prepare_study(next_dir, write_if_changed):
    chunks = next_dir / 'static/chunks'
    names = {}
    generated = {}
    for original, (module_id, require, component, transform) in BUNDLES.items():
        chunk_id = original.split('-')[0]
        source = transform((chunks / original).read_text('utf8'))
        start = module_id + ':(e,t,' + require + ')=>{"use strict";'
        factory = Path(__file__).with_name(component).read_text('utf8')
        invoke = f'({require}(12115),{require}(22356));'
        data = replace_once(source, start, start + 'const DT=' + factory + invoke).encode()
        digest = hashlib.sha256(data).hexdigest()[:16]
        name = f'{chunk_id}-{digest}.js'
        if not (chunks / name).is_file() or (chunks / name).read_bytes() != data:
            subprocess.run(['node', '--check', '-'], input=data, check=True)
        generated[chunks / name] = data
        names[chunk_id.encode()] = name.encode()

    # Validate every chunk before switching references. Keep immutable URLs
    # available for users who already have a tab open.
    pattern = re.compile(rb'(?<![0-9])(7764|5305|4551)-[0-9a-f]{16}\.js')
    found = {key: 0 for key in names}
    refs = list(chunks.glob('webpack-*.js')) + list(next_dir.glob('*.json'))
    refs.extend(p for p in (next_dir / 'server').rglob('*')
                if p.suffix in {'.html', '.rsc', '.js', '.json', '.segment'})
    for path in refs:
        data = path.read_bytes()
        hits = set(pattern.findall(data))
        for key in hits:
            found[key] += 1
        if hits:
            generated[path] = pattern.sub(lambda match: names[match[1]], data)
    if not all(found.values()):
        raise RuntimeError(f'Missing web bundle references: {found}')
    for path, data in generated.items():
        write_if_changed(path, data)
    for key, name in names.items():
        print(name.decode(), found[key], 'references')
