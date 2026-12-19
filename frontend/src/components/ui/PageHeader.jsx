// `marker` is the one word of `title` drawn with a highlighter behind it.
export default function PageHeader({ title, marker, subtitle, actions }) {
  const i = marker ? title.indexOf(marker) : -1
  return (
    <header className="mb-5 flex flex-wrap items-end gap-3">
      <div className="min-w-0 flex-1 basis-full sm:basis-0">
        <h1 className="text-3xl font-extrabold leading-tight sm:text-4xl">
          {i < 0 ? (
            title
          ) : (
            <>
              {title.slice(0, i)}
              <span className="marker">{marker}</span>
              {title.slice(i + marker.length)}
            </>
          )}
        </h1>
        {subtitle && <p className="mt-1 text-sm text-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  )
}
