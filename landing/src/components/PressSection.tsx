const STORY_URL =
  'https://cbs6albany.com/news/wellness-watch/after-countless-pharmacy-calls-rexford-man-builds-app-to-find-adhd-meds-faster'
// CBS6 (WRGB) footage, embedded with the station's permission.
const MEDIA_URL =
  'https://harvest-media-clips.sinclairstoryline.com/UPLOAD/9cbf2188-6d3d-4a6e-ba0d-287d953c0f0a'

export function PressSection() {
  return (
    <section className="flex flex-col items-center justify-center px-6 py-16 text-center">
      <p className="mb-2 text-sm font-medium uppercase tracking-widest text-[#F97316]">As seen on CBS6 Albany</p>
      <h2 className="mb-6 max-w-2xl text-2xl font-bold leading-snug text-[#F0F6FC] sm:text-3xl">
        After countless pharmacy calls, Rexford man builds app to find ADHD meds faster
      </h2>
      <video
        controls
        playsInline
        preload="none"
        poster={`${MEDIA_URL}/thumbnails/000005.jpg`}
        aria-label="CBS6 Albany news story about MedScout"
        className="aspect-video w-full max-w-3xl rounded-xl border border-[#30363D] bg-black"
      >
        <source src={`${MEDIA_URL}/mp4/index.mp4`} type="video/mp4" />
      </video>
      <p className="mt-4 text-sm text-[#8B949E]">
        Video courtesy of CBS6 Albany (WRGB).{' '}
        <a href={STORY_URL} target="_blank" rel="noopener noreferrer" className="underline hover:text-[#F97316]">
          Read the full story
        </a>
      </p>
    </section>
  )
}
