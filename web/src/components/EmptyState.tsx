interface EmptyStateProps {
  title: string
  description: string
}

export function EmptyState({ title, description }: EmptyStateProps) {
  return (
    <section className="empty-state">
      <span className="empty-state-mark" aria-hidden="true">—</span>
      <h2>{title}</h2>
      <p>{description}</p>
    </section>
  )
}
