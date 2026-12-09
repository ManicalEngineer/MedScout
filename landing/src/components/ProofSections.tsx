import Image from 'next/image'
import { FOUNDER, TESTIMONIALS } from '@/content/proof'

export function FounderSection() {
  if (!FOUNDER.name || !FOUNDER.story.length) return null
  return (
    <section className="flex flex-col items-center gap-4 px-6 py-16 text-center">
      <h2 className="text-2xl font-bold text-[#F0F6FC] sm:text-3xl">Why I built MedScout.</h2>
      {FOUNDER.photo && (
        <Image src={FOUNDER.photo} alt={FOUNDER.name} width={128} height={128} className="h-32 w-32 rounded-full object-cover" />
      )}
      {FOUNDER.story.map((p) => (
        <p key={p} className="max-w-xl leading-relaxed text-[#8B949E]">{p}</p>
      ))}
      <p className="text-sm text-[#F0F6FC]">
        {FOUNDER.name}, {FOUNDER.title}
        {FOUNDER.links.map((l) => (
          <a key={l.url} href={l.url} className="ml-3 text-[#F97316] underline">{l.label}</a>
        ))}
      </p>
    </section>
  )
}

export function TestimonialSection() {
  if (!TESTIMONIALS.length) return null
  return (
    <section className="mx-auto grid max-w-5xl gap-4 px-6 py-16 md:grid-cols-3">
      {TESTIMONIALS.map((t) => (
        <figure key={t.quote} className="rounded-xl border border-[#30363D] bg-[#161B22] p-5">
          <blockquote className="text-[#F0F6FC]">&ldquo;{t.quote}&rdquo;</blockquote>
          <figcaption className="mt-3 flex items-center gap-2 text-sm text-[#8B949E]">
            {t.photo && <Image src={t.photo} alt="" width={32} height={32} className="h-8 w-8 rounded-full object-cover" />}
            {t.firstName}
          </figcaption>
        </figure>
      ))}
    </section>
  )
}
