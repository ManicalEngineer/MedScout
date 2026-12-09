import Link from 'next/link'
import { SiteNav } from './SiteNav'
import { StoreBadges } from './StoreBadges'

/** Shell for the text pages (pricing, FAQ, guides). */
export function ContentPage({ src, children }: { src: string; children: React.ReactNode }) {
  return (
    <>
      <SiteNav />
      <main className="mx-auto w-full max-w-2xl px-6 py-12 leading-relaxed text-[#8B949E] [&_a]:underline [&_h1]:mb-4 [&_h1]:text-3xl [&_h1]:font-bold [&_h1]:text-[#F0F6FC] [&_h2]:mb-2 [&_h2]:mt-8 [&_h2]:text-xl [&_h2]:font-semibold [&_h2]:text-[#F0F6FC] [&_li]:mb-1 [&_p]:mb-4 [&_ul]:mb-4 [&_ul]:list-disc [&_ul]:pl-5">
        {children}
      </main>
      <div className="flex flex-col items-center gap-4 px-6 pb-16 text-sm text-[#8B949E]">
        <StoreBadges src={src} />
        <Link href="/" className="underline">Back to MedScout</Link>
      </div>
    </>
  )
}
