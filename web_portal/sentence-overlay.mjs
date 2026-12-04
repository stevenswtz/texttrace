// Adapter for the existing editor. Never insert user content via innerHTML.
// Requires same-origin HTTPS/localhost WebCrypto. Does not make any predictions.
export async function sha256(text) {
  if (!globalThis.crypto?.subtle) throw new Error('Secure context required');
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return Array.from(new Uint8Array(bytes), b => b.toString(16).padStart(2,'0')).join('');
}
const labels = Object.freeze({ai_signal:'AI-like signal',human_signal:'Human-like signal',inconclusive:'Inconclusive',unavailable:'Not analyzed',not_applicable:'Not applicable'});
export async function renderSentenceOverlay(root, text, result, onSelect = () => {}) {
  if (await sha256(text) !== result.text_sha256) throw new Error('Analysis is out of date');
  if (result.browser_offset_unit !== 'utf16' || !Array.isArray(result.spans)) throw new Error('Unsupported offsets');
  const fragment = document.createDocumentFragment();
  let cursor=0;
  for (const s of result.spans) {
    const a=s.start_utf16,b=s.end_utf16;
    if (!Number.isInteger(a)||!Number.isInteger(b)||a<cursor||b<=a||b>text.length||!Object.hasOwn(labels,s.label)) throw new Error('Invalid span');
    const scored=['ai_signal','human_signal','inconclusive'].includes(s.label);
    if (scored && (!Number.isFinite(s.score)||s.score<0||s.score>1||!result.model_id||result.status!=='research')) throw new Error('Invalid model result');
    if (!scored && s.score!==null) throw new Error('Unexpected score');
    fragment.append(document.createTextNode(text.slice(cursor,a)));
    const node=document.createElement(scored?'button':'span');
    node.className='tt-sentence tt-'+s.label.replaceAll('_','-');
    node.textContent=text.slice(a,b);
    if (scored) {
      node.type='button'; node.setAttribute('aria-label',labels[s.label]+': '+node.textContent);
      node.addEventListener('click',()=>onSelect(s));
    }
    fragment.append(node);cursor=b;
  }
  fragment.append(document.createTextNode(text.slice(cursor)));
  root.replaceChildren(fragment);
  root.classList.add('tt-sentence-overlay');
}
