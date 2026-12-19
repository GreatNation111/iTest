/* Deliberately accepts only typographic markup and copies no attributes. */
function omrQuestionHtml(value) {
  const source = document.createElement('template');
  source.innerHTML = String(value ?? '');
  const output = document.createElement('div');
  const allowed = new Set(['p','br','b','strong','i','em','u','s','sub','sup','ul','ol','li','blockquote','code','pre','span']);
  const discard = new Set(['script','style','template','svg','math','iframe','object','embed','noscript']);
  function copy(children, to) {
    for (const node of children) {
      if (node.nodeType === 3) { to.append(document.createTextNode(node.data)); continue; }
      if (node.nodeType !== 1 || discard.has(node.localName)) continue;
      if (!allowed.has(node.localName)) { copy(node.childNodes, to); continue; }
      const next = document.createElement(node.localName);
      copy(node.childNodes, next);
      to.append(next);
    }
  }
  copy(source.content.childNodes, output);
  return output.innerHTML;
}

/* Assistant Markdown subset: headings, emphasis, inline code and simple lists.
   Generated markup is never parsed as HTML; unsupported syntax stays text. */
function omrRenderMarkdown(target, value) {
  const lines = String(value ?? '').replace(/\r\n?/g, '\n').split('\n');
  function inline(node, text) {
    const pattern = /(`([^`]+)`|\*\*([^*]+)\*\*|__([^_]+)__|\*([^*]+)\*|_([^_]+)_)/g;
    let start = 0;
    for (const hit of text.matchAll(pattern)) {
      node.append(text.slice(start, hit.index));
      const mark = document.createElement(hit[2] ? 'code' : (hit[3] || hit[4]) ? 'strong' : 'em');
      mark.textContent = hit[2] || hit[3] || hit[4] || hit[5] || hit[6];
      node.append(mark);
      start = hit.index + hit[0].length;
    }
    node.append(text.slice(start));
  }
  target.replaceChildren();
  let list, paragraph;
  for (const raw of lines) {
    const line = raw.trim();
    const item = line.match(/^([-+*]|\d+[.)])\s+(.+)$/);
    const heading = line.match(/^#{1,6}\s+(.+)$/);
    if (item) {
      paragraph = null;
      const tag = /^\d/.test(item[1]) ? 'ol' : 'ul';
      if (list?.localName !== tag) {
        list = document.createElement(tag);
        if (tag === 'ol') list.start = parseInt(item[1], 10);
        target.append(list);
      }
      const li = document.createElement('li');
      inline(li, item[2]);
      list.append(li);
    } else {
      list = null;
      if (!line) { paragraph = null; continue; }
      if (heading) {
        paragraph = null;
        const p = document.createElement('p');
        const strong = document.createElement('strong');
        inline(strong, heading[1]);
        p.append(strong);
        target.append(p);
      } else {
        if (!paragraph) {
          paragraph = document.createElement('p');
          target.append(paragraph);
        } else paragraph.append(document.createElement('br'));
        inline(paragraph, line);
      }
    }
  }
}
