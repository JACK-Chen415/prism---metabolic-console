import React, { useRef } from 'react';
import { gsap, SplitText, useGSAP } from '../utils/gsap';

interface SplashScreenProps {
  isExiting: boolean;
}

const SplashScreen: React.FC<SplashScreenProps> = ({ isExiting }) => {
  const rootRef = useRef<HTMLDivElement>(null);
  const auraRef = useRef<HTMLDivElement>(null);
  const emblemRef = useRef<HTMLDivElement>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const zhTitleRef = useRef<HTMLSpanElement>(null);
  const dividerRef = useRef<HTMLDivElement>(null);
  const sloganRef = useRef<HTMLHeadingElement>(null);
  const subSloganRef = useRef<HTMLParagraphElement>(null);

  useGSAP(
    () => {
      const mm = gsap.matchMedia();
      let splitTitle: SplitText | null = null;
      let splitSlogan: SplitText | null = null;

      mm.add({ reduceMotion: '(prefers-reduced-motion: reduce)' }, (context) => {
        if (context.conditions?.reduceMotion) return;

        const tl = gsap.timeline();

        if (auraRef.current) {
          tl.fromTo(
            auraRef.current,
            { scale: 0.65, opacity: 0 },
            { scale: 1.06, opacity: 1, duration: 0.85, ease: 'power2.out' },
            0
          );
        }

        if (emblemRef.current) {
          tl.fromTo(
            emblemRef.current,
            { scale: 0.85, y: 14, opacity: 0 },
            { scale: 1, y: 0, opacity: 1, duration: 0.7, ease: 'power3.out' },
            0.05
          );
          tl.to(emblemRef.current, {
            y: -4,
            duration: 2.2,
            repeat: -1,
            yoyo: true,
            ease: 'sine.inOut',
          });
        }

        if (titleRef.current) {
          splitTitle = SplitText.create(titleRef.current, { type: 'chars' });
          tl.from(
            splitTitle.chars,
            { y: 12, opacity: 0, stagger: 0.04, duration: 0.45, ease: 'power3.out', clearProps: 'transform,opacity' },
            0.22
          );
        }

        if (zhTitleRef.current) {
          tl.from(
            zhTitleRef.current,
            { y: 8, opacity: 0, duration: 0.4, ease: 'power2.out', clearProps: 'transform,opacity' },
            0.42
          );
        }

        if (dividerRef.current) {
          tl.fromTo(
            dividerRef.current,
            { scaleX: 0, opacity: 0 },
            { scaleX: 1, opacity: 0.4, transformOrigin: '50% 50%', duration: 0.5, ease: 'power2.out' },
            0.5
          );
        }

        if (sloganRef.current) {
          splitSlogan = SplitText.create(sloganRef.current, { type: 'chars' });
          tl.from(
            splitSlogan.chars,
            { y: 10, opacity: 0, stagger: 0.04, duration: 0.4, ease: 'power3.out', clearProps: 'transform,opacity' },
            0.58
          );
        }

        if (subSloganRef.current) {
          tl.from(
            subSloganRef.current,
            { y: 6, opacity: 0, duration: 0.4, ease: 'power2.out', clearProps: 'transform,opacity' },
            0.78
          );
        }
      });

      return () => {
        splitTitle?.revert();
        splitSlogan?.revert();
        mm.revert();
      };
    },
    { scope: rootRef }
  );

  useGSAP(
    () => {
      if (!isExiting || !rootRef.current) return;
      const mm = gsap.matchMedia();
      mm.add({ reduceMotion: '(prefers-reduced-motion: reduce)' }, (context) => {
        gsap.to(rootRef.current, {
          y: context.conditions?.reduceMotion ? 0 : -14,
          opacity: 0,
          scale: context.conditions?.reduceMotion ? 1 : 1.015,
          duration: context.conditions?.reduceMotion ? 0 : 0.32,
          ease: 'power2.in',
        });
      });
      return () => mm.revert();
    },
    { scope: rootRef, dependencies: [isExiting] }
  );

  return (
    <div ref={rootRef} className="fixed inset-0 z-50 flex flex-col items-center justify-between bg-[#050809]">
      {/* Abstract Background */}
      <div
        className="absolute inset-0 z-0 opacity-20 bg-cover bg-center mix-blend-overlay"
        style={{ backgroundImage: 'url("/images/bg-texture.png")' }}
      />

      <div className="relative z-10 flex flex-grow w-full items-center justify-center p-8">
        {/* Glow Effect */}
        <div
          ref={auraRef}
          className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-64 h-64 bg-primary/10 rounded-full blur-[80px]"
        ></div>

        {/* Prism Animation */}
        <div className="relative w-full max-w-[320px] aspect-square flex flex-col items-center justify-center">
          <div
            ref={emblemRef}
            className="w-full h-full bg-contain bg-center bg-no-repeat drop-shadow-[0_0_24px_rgba(122,160,160,0.22)]"
            style={{
              backgroundImage: 'url("/images/prism-logo.png")',
            }}
          />
        </div>
      </div>

      <div className="relative z-10 w-full px-6 pb-20 pt-4 flex flex-col items-center text-center">
        <div className="mb-8 flex flex-col items-center gap-3">
          <h1 ref={titleRef} className="text-white text-5xl font-light tracking-[0.2em] leading-tight ml-3 font-display">
            PRISM
          </h1>
          <span ref={zhTitleRef} className="text-white/90 text-2xl font-light tracking-[0.1em] mt-1 font-serif">
            (食鉴)
          </span>
        </div>

        <div ref={dividerRef} className="h-[1px] w-12 bg-gradient-to-r from-transparent via-primary to-transparent mb-8 opacity-40"></div>

        <div className="flex flex-col items-center gap-2">
          <h2 ref={sloganRef} className="text-white/80 text-xl font-normal tracking-[0.3em] font-serif">
            透视美食本质
          </h2>
          <p ref={subSloganRef} className="text-primary/70 text-[10px] font-medium uppercase tracking-[0.2em] opacity-60 font-display mt-1">
            See the Essence of Food
          </p>
        </div>
      </div>
    </div>
  );
};

export default SplashScreen;
