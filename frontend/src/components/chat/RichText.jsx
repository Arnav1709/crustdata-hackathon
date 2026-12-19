import { Fragment, useMemo } from 'react'

// Telegram's HTML subset (b i u s code pre a); everything else is reduced to its text.
const TAGS = { B: 'strong', STRONG: 'strong', I: 'em', EM: 'em', U: 'u', INS: 'u', S: 's', DEL: 's', STRIKE: 's', CODE: 'code', PRE: 'pre', A: 'a', BR: 'br' }
const SAFE_HREF = /^(https?:|tg:|upi:|mailto:|tel:)/i

function toReact(node, key) {
  if (node.nodeType === Node.TEXT_NODE) return node.nodeValue
  if (node.nodeType !== Node.ELEMENT_NODE) return null
  const children = Array.from(node.childNodes, (c, i) => toReact(c, i))
  const tag = TAGS[node.tagName]
  if (!tag) return <Fragment key={key}>{children}</Fragment>
  if (tag === 'br') return <br key={key} />
  if (tag === 'a') {
    const href = node.getAttribute('href') || ''
    if (!SAFE_HREF.test(href)) return <Fragment key={key}>{children}</Fragment>
    return (
      <a key={key} href={href} target="_blank" rel="noopener noreferrer" className="font-semibold text-sky-strong underline underline-offset-2">
        {children}
      </a>
    )
  }
  if (tag === 'code') return <code key={key} className="rounded bg-ink/10 px-1 font-mono text-[0.85em]">{children}</code>
  if (tag === 'pre') return <pre key={key} className="my-1 overflow-x-auto rounded-md bg-ink/10 p-2 font-mono text-xs">{children}</pre>
  const Tag = tag
  return <Tag key={key}>{children}</Tag>
}

export default function RichText({ text }) {
  const nodes = useMemo(() => {
    if (!text) return null
    const body = new DOMParser().parseFromString(`<body>${text}</body>`, 'text/html').body
    return Array.from(body.childNodes, (c, i) => toReact(c, i))
  }, [text])
  return <div className="whitespace-pre-wrap break-words">{nodes}</div>
}
