import { useId, useState } from 'react';
import { useFlags } from '../flags';
import { SettingsCard } from './AccountLayout';
import { DATA_SAVER_CHOICES, dataSaverChoice, dataSaverOn, setDataSaverChoice, type DataSaverChoice } from './dataSaver';
import './dataSaver.css';

/** The Data saver card under Data & privacy (cloud.data_saver, dataSaver.ts): when the songs next
 * to a cloud library transition, and the transition, play from smaller copies. The choice is kept
 * on this device and read by the player as each song starts. With the flag off, or not yet named
 * on by the account, the card is gone. */
export function DataSaverSetting() {
  useFlags();
  const shown = dataSaverOn();
  const name = useId();
  const [choice, setChoice] = useState<DataSaverChoice>(dataSaverChoice);
  if (!shown) return null;
  const choose = (next: DataSaverChoice) => {
    setDataSaverChoice(next);
    setChoice(next);
  };
  return (
    <SettingsCard
      id="cloud-data-saver"
      title="Data saver"
      about="Songs next to a transition made in your cloud library, and the transition itself, can play from smaller copies: about 1.2 MB a minute rather than 12 MB. Exports are always made from the lossless files."
    >
      <fieldset className="data-saver-choices">
        <legend className="visually-hidden">Use smaller copies</legend>
        {DATA_SAVER_CHOICES.map((option) => (
          <label key={option.value}>
            <input type="radio" name={name} value={option.value} checked={choice === option.value} onChange={() => choose(option.value)} />
            <span><b>{option.label}</b><span>{option.about}</span></span>
          </label>
        ))}
      </fieldset>
      <p className="acct-card-about">Kept on this device. It applies from the next song.</p>
    </SettingsCard>
  );
}
