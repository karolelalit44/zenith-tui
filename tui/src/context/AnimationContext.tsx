import React, { createContext, useContext, useEffect, useRef, useState } from 'react';

interface AnimationContextValue {
  tick: number;
}

const AnimationContext = createContext<AnimationContextValue>({ tick: 0 });

export const AnimationProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [tick, setTick] = useState(0);
  const frameRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    frameRef.current = setInterval(() => setTick((t) => t + 1), 100);
    return () => {
      if (frameRef.current !== null) clearInterval(frameRef.current);
    };
  }, []);

  return <AnimationContext.Provider value={{ tick }}>{children}</AnimationContext.Provider>;
};

export function useAnimationTick(): number {
  return useContext(AnimationContext).tick;
}
