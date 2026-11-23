import React, { useState } from "react";

interface ButtonProps {
  label: string;
  onClick: () => void;
}

/** A simple counter button. */
export function Counter({ label }: { label: string }) {
  const [count, setCount] = useState(0);
  const increment = () => setCount(count + 1);
  return (
    <button onClick={increment}>
      {label}: {count}
    </button>
  );
}

export const Badge = ({ text }: { text: string }) => (
  <span className="badge">
    {text}
    <i className="icon" />
  </span>
);

const Hidden = () => {
  const x = 1;
  const y = 2;
  return <div>{x + y}</div>;
};

export default Counter;