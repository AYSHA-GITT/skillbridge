import React from 'react';

/**
 * Shows the Markdown that AI answers use: headings, bulleted and numbered lists, bold,
 * italic, inline code and rules. It only creates React elements from plain text (never raw
 * HTML), so tags or scripts inside the text are displayed as text. Links stay plain text.
 */
const INLINE = /(\*{2,3}[^*\n]+\*{2,3}|\*[^\s*](?:[^*\n]*[^\s*])?\*|`[^`\n]+`)/g;

function inline(text) {
  return text.split(INLINE).map((part, i) => {
    if (i % 2 === 0) return part; // text between the matches
    if (part.startsWith('`')) {
      return <code key={i} className="px-1 rounded bg-white/10 font-mono text-[0.9em]">{part.slice(1, -1)}</code>;
    }
    if (part.startsWith('**')) {
      return <strong key={i} className="font-semibold text-white">{part.replace(/^\*+|\*+$/g, '')}</strong>;
    }
    return <em key={i}>{part.slice(1, -1)}</em>;
  });
}

function parse(source) {
  const blocks = [];
  let open = null; // the paragraph or list that the next line may continue
  let afterBlank = false;
  String(source || '').replace(/\r\n?/g, '\n').split('\n').forEach((raw) => {
    const line = raw.trim();
    if (!line) {
      afterBlank = true;
      return;
    }
    const heading = line.match(/^(#{1,6})\s+(.+?)\s*#*$/);
    const item = line.match(/^(?:([-*•+])|(\d{1,3})[.)])\s+(.+)$/);
    if (/^([-*_])(\s*\1){2,}$/.test(line)) {
      blocks.push({ type: 'rule' });
      open = null;
    } else if (heading) {
      blocks.push({ type: 'heading', level: heading[1].length, text: heading[2] });
      open = null;
    } else if (item) {
      const type = item[1] ? 'ul' : 'ol';
      const nested = /^(\t| {2,})/.test(raw);
      if (open?.type !== type || open.nested !== nested) {
        open = { type, nested, items: [] };
        blocks.push(open);
      }
      open.items.push({ number: item[2] ? Number(item[2]) : undefined, text: item[3] });
    } else if (open?.items && !afterBlank) {
      open.items[open.items.length - 1].text += ` ${line}`;
    } else if (open?.type === 'p' && !afterBlank) {
      open.lines.push(line);
    } else {
      open = { type: 'p', lines: [line] };
      blocks.push(open);
    }
    afterBlank = false;
  });
  return blocks;
}

export default function SimpleMarkdown({ text }) {
  return (
    <div className="space-y-3">
      {parse(text).map((block, i) => {
        if (block.type === 'rule') return <hr key={i} className="border-white/10" />;
        if (block.type === 'heading') {
          const Tag = block.level <= 2 ? 'h4' : 'h5'; // below the page's own h1 and h3
          return (
            <Tag key={i} className={`font-heading font-semibold text-white ${block.level <= 2 ? 'text-base' : 'text-sm'}`}>
              {inline(block.text)}
            </Tag>
          );
        }
        if (block.items) {
          const List = block.type;
          return (
            <List key={i} className={`${block.type === 'ul' ? 'list-disc' : 'list-decimal'} space-y-1 ${block.nested ? 'pl-10' : 'pl-5'}`}>
              {block.items.map((it, n) => <li key={n} value={it.number}>{inline(it.text)}</li>)}
            </List>
          );
        }
        return (
          <p key={i}>
            {block.lines.map((l, n) => (
              <React.Fragment key={n}>{n > 0 && <br />}{inline(l)}</React.Fragment>
            ))}
          </p>
        );
      })}
    </div>
  );
}
