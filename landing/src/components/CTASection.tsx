'use client'

import { useState, useRef, useEffect } from 'react'
import Link from 'next/link'
import Image from 'next/image'
import posthog from 'posthog-js'
import { StoreBadges } from './StoreBadges'

const perks = [
  { icon: '🗺️', label: 'Regional heatmaps' },
  { icon: '🔔', label: 'Shortage alerts' },
]

function ThankYouPanel() {
  const [feedback, setFeedback] = useState('')
  const [feedbackStatus, setFeedbackStatus] = useState<'idle' | 'submitted' | 'skipped'>('idle')

  function handleFeedbackSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!feedback.trim()) return
    posthog.capture('waitlist_feedback', { response: feedback.trim() })
    setFeedbackStatus('submitted')
  }

  function handleSkip() {
    posthog.capture('waitlist_feedback_skipped')
    setFeedbackStatus('skipped')
  }

  if (feedbackStatus === 'submitted' || feedbackStatus === 'skipped') {
    return (
      <div className="flex w-full flex-col items-center gap-3 rounded-xl border border-[#22C55E]/20 bg-[#22C55E]/5 px-8 py-8">
        <span className="text-4xl">🙏</span>
        <p className="font-semibold text-[#F0F6FC]">
          {feedbackStatus === 'submitted' ? 'Your insight helps us build the right thing.' : 'No worries — we\'ll be in touch.'}
        </p>
        <p className="text-sm text-[#8B949E]">
          MedScout is available now on the App Store and Google Play. We&apos;ll send you product updates.
        </p>
      </div>
    )
  }

  return (
    <div className="flex w-full flex-col gap-4 rounded-xl border border-[#30363D] bg-[#161B22] px-6 py-6">
      {/* Confirmation line */}
      <div className="flex items-center gap-3">
        <span
          className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[#22C55E]/15 text-sm text-[#22C55E]"
        >
          ✓
        </span>
        <p className="font-semibold text-[#22C55E]">You&apos;re subscribed.</p>
      </div>

      <div className="h-px bg-[#30363D]" />

      {/* Follow-up question */}
      <div className="flex flex-col gap-1">
        <p className="text-sm font-medium text-[#F0F6FC]">One quick question while you&apos;re here:</p>
        <p className="text-base font-semibold leading-snug text-[#F0F6FC]">
          What&apos;s the single most frustrating part of your monthly pharmacy routine?
        </p>
        <p className="text-xs text-[#8B949E]">
          Your answer directly shapes what we prioritize first. Takes 30 seconds.
        </p>
      </div>

      <form onSubmit={handleFeedbackSubmit} className="flex flex-col gap-3">
        <textarea
          value={feedback}
          onChange={(e) => setFeedback(e.target.value)}
          placeholder="e.g. &quot;I have to call 15+ pharmacies and they always say check back later with no timeline.&quot;"
          rows={3}
          className="w-full resize-none rounded-lg border border-[#30363D] bg-[#0D1117] px-4 py-3 text-sm text-[#F0F6FC] placeholder-[#8B949E] outline-none transition-colors focus:border-[#F97316] focus:ring-1 focus:ring-[#F97316]"
        />
        <div className="flex gap-3">
          <button
            type="submit"
            disabled={!feedback.trim()}
            className="flex-1 rounded-lg bg-[#F97316] py-3 text-sm font-semibold text-white transition-colors hover:bg-[#EA6C0A] disabled:opacity-40"
          >
            Share My Experience →
          </button>
          <button
            type="button"
            onClick={handleSkip}
            className="rounded-lg border border-[#30363D] bg-[#0D1117] px-4 py-3 text-sm text-[#8B949E] transition-colors hover:text-[#F0F6FC]"
          >
            Skip
          </button>
        </div>
      </form>
    </div>
  )
}

export function CTASection({ qrSvg }: { qrSvg: string }) {
  const [email, setEmail] = useState('')
  const [status, setStatus] = useState<'idle' | 'loading' | 'success' | 'error'>('idle')
  const [errorMsg, setErrorMsg] = useState('')
  const sectionRef = useRef<HTMLElement>(null)
  const hasFiredViewRef = useRef(false)
  const hasFiredFocusRef = useRef(false)

  useEffect(() => {
    const el = sectionRef.current
    if (!el) return
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting && !hasFiredViewRef.current) {
          posthog.capture('cta_viewed')
          hasFiredViewRef.current = true
          observer.disconnect()
        }
      },
      { threshold: 0.5 },
    )
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  function handleEmailFocus() {
    if (hasFiredFocusRef.current) return
    posthog.capture('cta_email_focused')
    hasFiredFocusRef.current = true
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!email) return

    setStatus('loading')
    setErrorMsg('')

    try {
      const res = await fetch('/api/waitlist', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email }),
      })

      if (!res.ok) {
        const data = await res.json()
        throw new Error(data.error ?? 'Something went wrong')
      }

      posthog.identify(email)
      posthog.capture('waitlist_signup', { email })
      setStatus('success')
    } catch (err) {
      setStatus('error')
      setErrorMsg(err instanceof Error ? err.message : 'Something went wrong')
    }
  }

  return (
    <section
      ref={sectionRef}
      id="download"
      className="scroll-mt-24 relative flex min-h-screen flex-col items-center justify-center px-6 py-20 text-center overflow-hidden"
    >
      {/* Glow */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            'radial-gradient(ellipse 50% 35% at 50% 60%, rgba(249,115,22,0.07) 0%, transparent 70%)',
        }}
      />

      <div className="relative z-10 flex w-full max-w-xl flex-col items-center gap-8">
        {/* Badge */}
        <div className="flex items-center gap-3">
          <div className="h-px flex-1 bg-[#30363D]" style={{ maxWidth: 64 }} />
          <span className="text-xs font-medium uppercase tracking-widest text-[#8B949E]">
            Stop the monthly guessing game
          </span>
          <div className="h-px flex-1 bg-[#30363D]" style={{ maxWidth: 64 }} />
        </div>

        {/* Headline */}
        <div>
          <h2 className="mb-4 text-3xl font-bold leading-tight text-[#F0F6FC] sm:text-4xl lg:text-5xl">
            Know where it is{' '}
            <span className="text-[#F97316]">before you run out.</span>
          </h2>
          <p className="text-lg leading-relaxed text-[#8B949E]">
            Every contributor shares their fill status — you get real-time stock intelligence in return. Free, forever, for contributors.
          </p>
          <p className="mt-3 text-sm text-[#8B949E]">
            Not reporting yet? Call logging and your refill countdown are still free.
          </p>
          <p className="mt-3 text-[#F0F6FC]">
            Managing refills for a partner or kid? Track their calls and run-out dates too.
          </p>
        </div>

        <Image
          src="/screenshots/multi-medication.png"
          alt="MedScout profile screen tracking two medications and their days left (example data)"
          width={780}
          height={1695}
          sizes="240px"
          className="h-auto w-60 rounded-2xl border border-[#30363D]"
        />

        {/* Perks */}
        <div className="flex flex-wrap justify-center gap-3">
          {perks.map((p) => (
            <div
              key={p.label}
              className="flex items-center gap-2 rounded-full border border-[#30363D] bg-[#161B22] px-4 py-2 text-sm text-[#F0F6FC]"
            >
              <span>{p.icon}</span>
              <span>{p.label}</span>
            </div>
          ))}
        </div>

        {/* Get the app: badges everywhere, QR on wider screens */}
        <div className="flex w-full flex-col items-center gap-5">
          <StoreBadges src="download" />
          <div className="hidden items-center gap-4 rounded-xl border border-[#30363D] bg-[#161B22] p-4 text-left md:flex">
            <div
              className="h-28 w-28 shrink-0 overflow-hidden rounded-lg bg-white p-1.5"
              role="img"
              aria-label="QR code linking to the MedScout app"
              dangerouslySetInnerHTML={{ __html: qrSvg }}
            />
            <p className="text-sm text-[#8B949E]">
              <span className="block font-semibold text-[#F0F6FC]">On a computer?</span>
              Scan with your phone camera. It opens the right store.
            </p>
          </div>
        </div>

        {/* Product updates: deliberately low-key, secondary to installing */}
        <div id="updates" className="flex w-full flex-col items-center gap-3 border-t border-[#30363D] pt-8">
          {status === 'success' ? (
            <ThankYouPanel />
          ) : (
            <>
              <p className="text-sm text-[#8B949E]">Not ready to install? Get the occasional product update.</p>
              <form onSubmit={handleSubmit} className="flex w-full max-w-md flex-col gap-2 sm:flex-row">
                <label htmlFor="updates-email" className="sr-only">Email address</label>
                <input
                  id="updates-email"
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  onFocus={handleEmailFocus}
                  placeholder="you@example.com"
                  className="flex-1 rounded-lg border border-[#30363D] bg-[#161B22] px-3 py-2.5 text-sm text-[#F0F6FC] placeholder-[#8B949E] outline-none transition-colors focus:border-[#F97316] focus:ring-1 focus:ring-[#F97316]"
                />
                <button
                  type="submit"
                  disabled={status === 'loading'}
                  className="rounded-lg border border-[#30363D] bg-[#161B22] px-4 py-2.5 text-sm font-medium text-[#F0F6FC] transition-colors hover:border-[#8B949E] disabled:opacity-60 whitespace-nowrap"
                >
                  {status === 'loading' ? 'Subscribing…' : 'Get Updates'}
                </button>
              </form>

              {status === 'error' && (
                <p className="text-sm text-[#EF4444]">{errorMsg}</p>
              )}

              <p className="text-xs text-[#8B949E]">
                Product updates only. No spam. Unsubscribe anytime.
              </p>
            </>
          )}
        </div>

        <div className="flex flex-wrap justify-center gap-3 text-xs text-[#8B949E]">
          <Link href="/guides/adhd-medication-shortage" className="hover:text-[#F0F6FC]">Shortage guide</Link>
          <Link href="/guides/medscout-vs-calling-pharmacies" className="hover:text-[#F0F6FC]">MedScout vs. calling around</Link>
          <Link href="/pricing" className="hover:text-[#F0F6FC]">Pricing</Link>
          <Link href="/faq" className="hover:text-[#F0F6FC]">FAQ</Link>
        </div>

        <div className="flex items-center gap-3 text-xs text-[#30363D]">
          <span>MedScout · 2026</span>
          <span aria-hidden>·</span>
          <Link href="/privacy" className="transition-colors hover:text-[#8B949E]">
            Privacy Policy
          </Link>
          <span aria-hidden>·</span>
          <Link href="/terms" className="transition-colors hover:text-[#8B949E]">
            Terms
          </Link>
        </div>
      </div>
    </section>
  )
}
