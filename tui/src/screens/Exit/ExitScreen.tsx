import React, { useEffect } from 'react';

export const ExitScreen: React.FC = () => {
  useEffect(() => {
    process.exit(0);
  }, []);
  return null;
};
