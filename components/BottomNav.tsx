import React, { useLayoutEffect, useRef } from 'react';
import { View } from '../types';
import { Flip, gsap, useGSAP } from '../utils/gsap';

interface BottomNavProps {
  currentView: View;
  onViewChange: (view: View) => void;
}

const BottomNav: React.FC<BottomNavProps> = ({ currentView, onViewChange }) => {
  const isCameraActive = currentView === View.CAMERA;
  const navRef = useRef<HTMLElement>(null);
  const flipStateRef = useRef<Flip.FlipState | null>(null);
  const prismButtonRef = useRef<HTMLButtonElement>(null);
  const emblemRef = useRef<SVGSVGElement>(null);
  const rippleRef = useRef<HTMLDivElement>(null);
  const quickXRef = useRef<((value: number) => gsap.core.Tween) | null>(null);
  const quickYRef = useRef<((value: number) => gsap.core.Tween) | null>(null);
  const reduceMotionRef = useRef(false);

  const captureNavFlip = () => {
    if (!navRef.current || reduceMotionRef.current) return;
    const targets = navRef.current.querySelectorAll('[data-flip-id="nav-active-pill"], [data-flip-id="nav-active-bar"]');
    if (targets.length > 0) {
      flipStateRef.current = Flip.getState(targets);
    }
  };

  const handleSelectView = (view: View) => {
    if (view !== currentView) {
      captureNavFlip();
    }
    onViewChange(view);
  };

  useGSAP(
    () => {
      const mm = gsap.matchMedia();
      mm.add(
        {
          reduceMotion: '(prefers-reduced-motion: reduce)',
        },
        (context) => {
          const reduceMotion = Boolean(context.conditions?.reduceMotion);
          reduceMotionRef.current = reduceMotion;
          if (!reduceMotion && emblemRef.current) {
            quickXRef.current = gsap.quickTo(emblemRef.current, 'x', { duration: 0.35, ease: 'power3.out' });
            quickYRef.current = gsap.quickTo(emblemRef.current, 'y', { duration: 0.35, ease: 'power3.out' });
          } else {
            quickXRef.current = null;
            quickYRef.current = null;
          }
        }
      );
      return () => {
        mm.revert();
      };
    },
    { scope: navRef }
  );

  useLayoutEffect(() => {
    const state = flipStateRef.current;
    flipStateRef.current = null;
    if (!state || !navRef.current || reduceMotionRef.current) return;
    const targets = navRef.current.querySelectorAll('[data-flip-id="nav-active-pill"], [data-flip-id="nav-active-bar"]');
    if (targets.length === 0) return;

    const ctx = gsap.context(() => {
      Flip.from(state, {
        targets,
        duration: 0.36,
        ease: 'power3.out',
        simple: true,
        clearProps: 'transform',
      });
    }, navRef);

    return () => ctx.revert();
  }, [currentView]);

  const { contextSafe } = useGSAP({ scope: navRef });

  const handlePointerMove = contextSafe((e: React.PointerEvent<HTMLButtonElement>) => {
    if (reduceMotionRef.current || !prismButtonRef.current || !quickXRef.current || !quickYRef.current) return;
    const rect = prismButtonRef.current.getBoundingClientRect();
    const nx = ((e.clientX - rect.left) / rect.width - 0.5) * 2;
    const ny = ((e.clientY - rect.top) / rect.height - 0.5) * 2;
    quickXRef.current(nx * 3);
    quickYRef.current(ny * 3);
  });

  const handlePointerLeave = contextSafe(() => {
    if (!quickXRef.current || !quickYRef.current) return;
    quickXRef.current(0);
    quickYRef.current(0);
  });

  const handleCameraClick = contextSafe(() => {
    if (!reduceMotionRef.current && rippleRef.current) {
      gsap.fromTo(
        rippleRef.current,
        { scale: 0.9, opacity: 0.45 },
        { scale: 1.45, opacity: 0, duration: 0.45, ease: 'power2.out', overwrite: true }
      );
    }
    captureNavFlip();
    onViewChange(View.CAMERA);
  });

  const NavItem = ({ view, icon, label }: { view: View; icon: string; label: string }) => {
    const isActive = currentView === view;
    return (
      <button
        type="button"
        onClick={() => handleSelectView(view)}
        aria-current={isActive ? 'page' : undefined}
        className={`relative flex h-14 w-12 flex-col items-center justify-center gap-1 rounded-2xl transition-colors duration-300 ${
          isActive ? 'text-white' : 'text-white/30 hover:bg-white/[0.04] hover:text-white/65'
        }`}
      >
        {isActive && (
          <span
            data-flip-id="nav-active-pill"
            className="pointer-events-none absolute inset-0 rounded-2xl bg-white/[0.07] shadow-[inset_0_1px_0_rgba(255,255,255,0.08)]"
          />
        )}
        <span
          className={`material-symbols-outlined relative z-10 text-[23px] transition-transform duration-300 ${
            isActive ? 'icon-filled text-primary drop-shadow-[0_0_10px_rgba(17,196,212,0.35)]' : 'scale-95'
          }`}
        >
          {icon}
        </span>
        <span className={`relative z-10 text-[10px] font-medium font-serif leading-none ${isActive ? 'text-white/90' : 'text-white/35'}`}>
          {label}
        </span>
        {isActive && (
          <span
            data-flip-id="nav-active-bar"
            className="pointer-events-none absolute -bottom-1 z-10 h-0.5 w-5 rounded-full bg-primary shadow-[0_0_10px_rgba(17,196,212,0.6)]"
          />
        )}
      </button>
    );
  };

  return (
    <nav ref={navRef} className="fixed bottom-0 left-0 right-0 max-w-md mx-auto z-50" aria-label="底部导航">
      {/* Glassmorphism Background */}
      <div className="absolute inset-0 bg-[#080c0d]/95 backdrop-blur-xl border-t border-white/5"></div>

      <div className="relative flex h-20 items-center justify-between px-7 pb-2">
        <NavItem view={View.HOME} icon="home_app_logo" label="首页" />
        <NavItem view={View.LOG} icon="edit_note" label="日志" />

        {/* Spacer for the central button */}
        <div className="w-20"></div>

        <NavItem view={View.CHAT} icon="chat_bubble" label="AI" />
        <NavItem view={View.PROFILE} icon="person" label="我的" />
      </div>

      {/* Floating Central Prism Button — Smoked Obsidian-Jade & Brushed Platinum Optical Craft */}
      <div className="absolute -top-9 left-1/2 flex -translate-x-1/2 flex-col items-center gap-1.5">
        <div className="relative flex items-center justify-center">
          {/* Restrained Smoked-Jade Micro Glow */}
          <div
            className={`prism-breathe pointer-events-none absolute -inset-1.5 rounded-full blur-[10px] transition-colors duration-500 ${
              isCameraActive
                ? 'bg-[radial-gradient(circle,rgba(17,196,212,0.22)_0%,transparent_70%)]'
                : 'bg-[radial-gradient(circle,rgba(122,160,160,0.14)_0%,transparent_70%)]'
            }`}
          />

          {/* Click Optical Ripple */}
          <div
            ref={rippleRef}
            className="pointer-events-none absolute inset-0 rounded-full border border-[#d6ecec]/40 opacity-0"
          />

          {/* 1px Brushed Platinum & Smoked Jade Bezel Ring */}
          <div
            className={`relative overflow-hidden rounded-full p-[1px] transition-all duration-500 ${
              isCameraActive
                ? 'shadow-[0_12px_26px_rgba(0,0,0,0.72),0_0_14px_rgba(17,196,212,0.22)]'
                : 'shadow-[0_12px_26px_rgba(0,0,0,0.68),0_0_10px_rgba(122,160,160,0.10)]'
            }`}
          >
            {/* Precision Single-Arc Brushed Platinum Orbit */}
            <div
              className="prism-orbit pointer-events-none absolute -inset-4"
              style={{
                background:
                  'conic-gradient(from 0deg, rgba(255,255,255,0.06) 0deg, rgba(226,238,237,0.48) 28deg, rgba(122,160,160,0.22) 72deg, rgba(255,255,255,0.05) 130deg, rgba(255,255,255,0.04) 360deg)',
              }}
            />

            <button
              ref={prismButtonRef}
              type="button"
              onClick={handleCameraClick}
              onPointerMove={handlePointerMove}
              onPointerLeave={handlePointerLeave}
              aria-label="拍照或从相册记录饮食"
              className="group relative flex h-[68px] w-[68px] items-center justify-center overflow-hidden rounded-full bg-gradient-to-b from-[#172123] via-[#0c1214] to-[#070a0b] shadow-[inset_0_1px_1px_rgba(255,255,255,0.14),inset_0_-12px_18px_rgba(0,0,0,0.72)] transition-transform duration-300 ease-out hover:scale-[1.02] active:scale-95"
            >
              {/* Soft Top Diffuse Reflection & Deep Jade Depth */}
              <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_50%_0%,rgba(255,255,255,0.10),transparent_56%)]" />
              <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_35%_72%,rgba(122,160,160,0.10),transparent_60%)]" />

              {/* Hairline Inner Chamfer */}
              <div className="pointer-events-none absolute inset-[3px] rounded-full border border-white/[0.09]" />

              {/* High-Craft Smoked Jade & Brushed Silver 3D Prism SVG */}
              <svg
                ref={emblemRef}
                className="prism-float relative z-10 h-9 w-9 translate-y-[1px] drop-shadow-[0_4px_10px_rgba(0,0,0,0.65)] transition-transform duration-500 ease-out group-hover:scale-105"
                viewBox="0 0 32 32"
                fill="none"
                xmlns="http://www.w3.org/2000/svg"
              >
                <defs>
                  <linearGradient id="prism_left_face" x1="16" y1="4.5" x2="5" y2="24" gradientUnits="userSpaceOnUse">
                    <stop offset="0%" stopColor={isCameraActive ? '#7bc9ce' : '#b7d5d6'} />
                    <stop offset="54%" stopColor={isCameraActive ? '#2b7d85' : '#4f7d80'} />
                    <stop offset="100%" stopColor={isCameraActive ? '#122a2e' : '#172c2f'} />
                  </linearGradient>
                  <linearGradient id="prism_right_face" x1="16" y1="4.5" x2="27" y2="24" gradientUnits="userSpaceOnUse">
                    <stop offset="0%" stopColor="#e8efef" stopOpacity="0.94" />
                    <stop offset="56%" stopColor="#8ea3a4" stopOpacity="0.82" />
                    <stop offset="100%" stopColor="#26373a" stopOpacity="0.94" />
                  </linearGradient>
                  <linearGradient id="prism_base_face" x1="16" y1="18.2" x2="16" y2="25.2" gradientUnits="userSpaceOnUse">
                    <stop offset="0%" stopColor="#0d1618" />
                    <stop offset="100%" stopColor="#050a0b" />
                  </linearGradient>
                  <linearGradient id="prism_edge_hi" x1="16" y1="4.5" x2="16" y2="24" gradientUnits="userSpaceOnUse">
                    <stop offset="0%" stopColor="#ffffff" stopOpacity="0.68" />
                    <stop offset="100%" stopColor="#9ec2c3" stopOpacity="0.20" />
                  </linearGradient>
                </defs>

                {/* Left Smoked-Jade Facet */}
                <path
                  d="M16 4.5L5.2 23.6L16 18.2V4.5Z"
                  fill="url(#prism_left_face)"
                />
                {/* Right Brushed-Silver Facet */}
                <path
                  d="M16 4.5L26.8 23.6L16 18.2V4.5Z"
                  fill="url(#prism_right_face)"
                />
                {/* Bottom Obsidian Shadow Facet */}
                <path
                  d="M5.2 23.6L16 18.2L26.8 23.6L16 25.2L5.2 23.6Z"
                  fill="url(#prism_base_face)"
                />

                {/* Crisp Micro Ridges */}
                <path
                  d="M16 4.5L5.2 23.6M16 4.5L26.8 23.6M16 4.5V18.2"
                  stroke="url(#prism_edge_hi)"
                  strokeWidth="0.7"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <path
                  d="M5.2 23.6L16 18.2L26.8 23.6"
                  stroke="rgba(183,213,214,0.28)"
                  strokeWidth="0.6"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </button>
          </div>
        </div>

        <div className="text-center leading-none">
          <div className={`text-[11px] font-semibold font-serif transition-colors ${isCameraActive ? 'text-primary' : 'text-slate-100/90'}`}>
            记录饮食
          </div>
          <div className="mt-0.5 text-[8px] font-medium tracking-[0.08em] text-white/45">拍照 · 相册</div>
        </div>
      </div>
    </nav>
  );
};

export default BottomNav;
