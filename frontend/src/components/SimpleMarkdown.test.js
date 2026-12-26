import { render } from '@testing-library/react';
import SimpleMarkdown from './SimpleMarkdown';

const show = (text) => render(<SimpleMarkdown text={text} />).container;
const all = (el, tag) => [...el.querySelectorAll(tag)].map((e) => e.textContent);

test('bold, italic and code', () => {
  const el = show('Strong in **SQL**, **Power BI** and *some* `pandas`. ***Very*** good.');
  expect(all(el, 'strong')).toEqual(['SQL', 'Power BI', 'Very']);
  expect(all(el, 'em')).toEqual(['some']);
  expect(all(el, 'code')).toEqual(['pandas']);
  expect(el.textContent).toBe('Strong in SQL, Power BI and some pandas. Very good.');
});

test('headings', () => {
  const el = show('## Summary\nText\n### Next **steps**\n#### Detail');
  expect(all(el, 'h4')).toEqual(['Summary']);
  expect(all(el, 'h5')).toEqual(['Next steps', 'Detail']);
  expect(el.textContent).not.toContain('#');
});

test('bulleted, numbered and nested lists', () => {
  const el = show('Plan:\n1. **Learn** Tableau\n   - Charts\n   - Dashboards\n2. Practise\n\n* One\n\n* Two\n- Three\n  continued');
  expect(all(el, 'ol li')).toEqual(['Learn Tableau', 'Practise']);
  expect([...el.querySelectorAll('ol li')].map((li) => li.value)).toEqual([1, 2]); // numbering survives the nested list
  expect(all(el, 'ul li')).toEqual(['Charts', 'Dashboards', 'One', 'Two', 'Three continued']);
});

test('paragraphs, line breaks and rules', () => {
  const el = show('First\nsecond line\n\nNext paragraph\n\n---\n\nEnd');
  expect(all(el, 'p')).toEqual(['Firstsecond line', 'Next paragraph', 'End']);
  expect(el.querySelectorAll('br')).toHaveLength(1);
  expect(el.querySelectorAll('hr')).toHaveLength(1);
});

test('ordinary text with symbols is left alone', () => {
  for (const text of ['2 * 3 * 4 = 24', 'C# and C++ and snake_case_name', 'an unfinished **bold', '[Source: 1]', '#hashtag', '-5 degrees']) {
    const el = show(text);
    expect(el.textContent).toBe(text);
    expect(el.querySelector('strong, em, li, h4, h5')).toBeNull();
  }
});

test('HTML, scripts and links in the text are never turned into elements', () => {
  const text = '**<img src=x onerror=alert(1)>** <script>alert(1)</script> [click](javascript:alert(1))';
  const el = show(text);
  expect(el.querySelector('img, script, a')).toBeNull();
  expect(el.textContent).toBe(text.replace(/\*\*/g, ''));
});

test('empty input shows nothing', () => {
  for (const text of [undefined, null, '', '\n \n']) expect(show(text).textContent).toBe('');
});
