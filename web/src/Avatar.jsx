import { useState } from "react";

function initials(name) {
  const words = name.split(/\s+/).filter((word) => /^[\p{L}\p{N}]/u.test(word));
  return words.slice(0, 2).map((word) => word[0].toUpperCase()).join("");
}

export default function Avatar({ name, image, large = false }) {
  const [failed, setFailed] = useState(false);
  const className = large ? "avatar avatar-large" : "avatar";

  if (image && !failed) {
    return (
      <img className={className} src={image} alt="" loading="lazy" onError={() => setFailed(true)} />
    );
  }

  return (
    <span className={className} aria-hidden="true">
      {initials(name)}
    </span>
  );
}
