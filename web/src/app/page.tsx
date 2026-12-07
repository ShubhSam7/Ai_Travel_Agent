import { TripForm } from "@/features/trip-form/components/TripForm";

export default function Home() {
  return (
    <div className="narrow">
      <section className="intro">
        <h1>Where to next?</h1>
        <p className="muted">
          Tell us where you’re starting, when, and what you love. We’ll check the season, find trains, buses and cabs both ways, pick
          stays that fit your budget, and lay out each day.
        </p>
      </section>
      <TripForm />
    </div>
  );
}
