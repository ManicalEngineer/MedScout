import Link from 'next/link'
import { StoreBadge } from './StoreBadges'

const LINKS = [
  { href: '/#how-it-works', label: 'How it works' },
  { href: '/#community-map', label: 'Community map' },
  { href: '/#download', label: 'Download' },
]

export function SiteNav() {
  return (
    <header className="sticky top-0 z-50 border-b border-[#30363D] bg-[#0D1117]/95 backdrop-blur">
      <nav className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-1">
        <Link href="/" className="text-xl font-bold tracking-tight text-[#F0F6FC]">
          Med<span className="text-[#F97316]">Scout</span>
        </Link>
        <div className="order-3 flex w-full justify-between text-sm text-[#8B949E] sm:order-none sm:w-auto sm:gap-6">
          {LINKS.map((l) => (
            <a key={l.href} href={l.href} className="py-1.5 transition-colors hover:text-[#F0F6FC]">{l.label}</a>
          ))}
        </div>
        <div className="flex [&>a]:[--bh:36px]">
          <StoreBadge store="ios" src="nav" />
        </div>
      </nav>
    </header>
  )
}
