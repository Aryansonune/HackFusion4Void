export interface SkeletonProps {
  width?: string | number
  height?: string | number
  count?: number
  className?: string
}

export function Skeleton({ width = '100%', height = 14, count = 1, className = '' }: SkeletonProps) {
  const items = Array.from({ length: count })
  return (
    <>
      {items.map((_, index) => (
        <span
          key={index}
          aria-hidden="true"
          className={['hf-skeleton', className].filter(Boolean).join(' ')}
          style={{ width, height }}
        />
      ))}
    </>
  )
}

export function CardSkeleton({ lines = 3 }: { lines?: number }) {
  return (
    <div className="hf-card stack" aria-busy="true" aria-label="Loading content">
      <Skeleton width="42%" height={18} />
      {Array.from({ length: lines }).map((_, idx) => (
        <Skeleton key={idx} width={idx === lines - 1 ? '68%' : '96%'} height={13} />
      ))}
    </div>
  )
}
