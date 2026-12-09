import { ChevronDown } from 'lucide-react'
import { GetAppButton } from './GetAppButton'
import { StoreBadges } from './StoreBadges'

export function HeroSection({ qrSvg }: { qrSvg: string }) {
  return (
    <section className="relative flex min-h-[calc(100vh-4rem)] flex-col items-center justify-center px-6 pt-10 pb-24 text-center overflow-hidden">
      {/* Subtle radial glow behind headline */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            'radial-gradient(ellipse 60% 40% at 50% 45%, rgba(249,115,22,0.08) 0%, transparent 70%)',
        }}
      />

      <div className="relative z-10 flex max-w-3xl flex-col items-center gap-6">
        {/* Availability note */}
        <span className="animate-fade-up inline-flex items-center gap-2 rounded-full border border-[#F97316]/50 bg-[#F97316]/10 px-4 py-1.5 text-sm font-semibold text-[#F0F6FC] sm:text-base">
          <span
            className="inline-block h-2 w-2 rounded-full bg-[#22C55E]"
            style={{ animation: 'pulse-dot 2s ease-in-out infinite' }}
          />
          Now on the App Store and Google Play
        </span>

        {/* Who it's for */}
        <p className="animate-fade-up text-base font-semibold text-[#F97316] sm:text-lg">
          For people with ADHD prescriptions.
        </p>

        {/* Headline */}
        <h1 className="animate-fade-up-delay-1 text-4xl font-bold leading-tight tracking-tight text-[#F0F6FC] sm:text-5xl lg:text-7xl">
          Stop the{' '}
          <span className="text-[#F97316]">Pharmacy Scavenger Hunt.</span>
        </h1>

        {/* Subheadline */}
        <p className="animate-fade-up-delay-2 max-w-xl text-lg leading-relaxed text-[#8B949E] sm:text-xl">
          Calling 20 pharmacies every month isn&apos;t a medical plan&mdash;it&apos;s a second job.{' '}
          <span className="text-[#F0F6FC]">No calls. No drives. No panic.</span>
        </p>

        {/* Store badges: the main action */}
        <div className="animate-fade-up-delay-2">
          <StoreBadges src="hero" size="lg" />
        </div>

        {/* Smart link: phone → its store, desktop → QR panel */}
        <div className="animate-fade-up-delay-3 flex flex-col items-center gap-3">
          <GetAppButton qrSvg={qrSvg} />
          <p className="text-sm text-[#8B949E]">Free for contributors. Report what you find, get access free.</p>
          <p className="text-sm text-[#F0F6FC]">
            No ads. Reports aren&apos;t linked to your account. Your voice notes stay on your phone.
          </p>
        </div>

        {/* Feature tags */}
        <div className="animate-fade-up-delay-4 flex flex-wrap justify-center gap-3 text-sm text-[#8B949E]">
          {['Track calls in one tap', 'Predict your run-out date', 'See where others find stock'].map(
            (tag) => (
              <span
                key={tag}
                className="flex items-center gap-1.5 rounded-md border border-[#30363D] bg-[#161B22] px-3 py-1"
              >
                <span className="text-[#F97316]">→</span>
                {tag}
              </span>
            )
          )}
        </div>
      </div>

      {/* Scroll indicator */}
      <div className="absolute bottom-8 left-1/2 -translate-x-1/2 flex flex-col items-center gap-1 text-[#30363D]">
        <span className="text-xs tracking-widest uppercase text-[#8B949E] opacity-60">Explore</span>
        <ChevronDown size={20} className="animate-bounce text-[#8B949E] opacity-60" />
      </div>
    </section>
  )
}
