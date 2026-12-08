import React, { useRef } from 'react';
import BottomNav from './BottomNav';
import { View } from '../types';
import { gsap, useGSAP } from '../utils/gsap';

interface AppShellProps {
  currentView: View;
  onViewChange: (view: View) => void;
  children: React.ReactNode;
}

const HIDE_BOTTOM_NAV = new Set<View>([
  View.SPLASH,
  View.LOGIN,
  View.REGISTER,
  View.FORGOT_PASSWORD,
  View.CAMERA,
  View.SETTINGS,
  View.MESSAGES,
]);

const AppShell: React.FC<AppShellProps> = ({ currentView, onViewChange, children }) => {
  const mainRef = useRef<HTMLElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);

  useGSAP(
    () => {
      if (mainRef.current) {
        mainRef.current.scrollTop = 0;
      }
      const mm = gsap.matchMedia();
      mm.add({ reduceMotion: '(prefers-reduced-motion: reduce)' }, (context) => {
        if (context.conditions?.reduceMotion || !contentRef.current) return;
        gsap.fromTo(
          contentRef.current,
          { y: 8, opacity: 0 },
          { y: 0, opacity: 1, duration: 0.24, ease: 'power2.out', clearProps: 'transform,opacity' }
        );
      });
      return () => mm.revert();
    },
    { scope: mainRef, dependencies: [currentView] }
  );

  return (
    <div className="relative min-h-screen w-full max-w-md mx-auto bg-gradient-to-b from-[#0c1416] to-[#132320] overflow-hidden flex flex-col">
      <div
        className="fixed inset-0 z-0 pointer-events-none bg-cover bg-no-repeat opacity-30 mix-blend-overlay"
        style={{
          backgroundImage: 'url("/images/bg-texture.png")',
          backgroundPosition: '60% 44%',
        }}
      />
      <div
        className="fixed inset-x-0 bottom-0 h-1/2 pointer-events-none z-0 opacity-20 mix-blend-soft-light bg-cover bg-no-repeat"
        style={{
          backgroundImage: 'url("/images/bg-texture.png")',
          backgroundPosition: '60% bottom',
          WebkitMaskImage: 'linear-gradient(to top, black 0%, transparent 100%)',
          maskImage: 'linear-gradient(to top, black 0%, transparent 100%)',
        }}
      />

      <main ref={mainRef} className="flex-1 relative z-10 overflow-y-auto scroll-smooth no-scrollbar h-full">
        <div ref={contentRef} className="min-h-full">
          {children}
        </div>
      </main>

      {!HIDE_BOTTOM_NAV.has(currentView) && (
        <BottomNav currentView={currentView} onViewChange={onViewChange} />
      )}
    </div>
  );
};

export default AppShell;
