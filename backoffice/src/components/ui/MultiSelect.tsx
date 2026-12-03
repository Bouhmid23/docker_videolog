import { useState, type MouseEvent } from "react";
import { MultiSelect as MantineMultiSelect, type MultiSelectProps } from "@mantine/core";
import { ChevronDown } from "lucide-react";

/**
 * Sélecteur multiple Videolog : le chevron ouvre ET referme la liste,
 * Échap et le clic extérieur aussi ; jetons avec croix, recherche, bouton d'effacement.
 */
export function MultiSelect(props: MultiSelectProps) {
  const [opened, setOpened] = useState(false);
  return (
    <MantineMultiSelect
      searchable
      clearable
      hidePickedOptions={false}
      checkIconPosition="right"
      nothingFoundMessage="Aucun résultat"
      clearButtonProps={{ "aria-label": "Tout effacer" }}
      rightSection={
        <ChevronDown
          size={16}
          aria-hidden
          style={{ transition: "transform 150ms", transform: opened ? "rotate(180deg)" : "none" }}
        />
      }
      rightSectionPointerEvents="all"
      rightSectionProps={{
        style: { cursor: "pointer" },
        onMouseDown: (e: MouseEvent) => {
          e.preventDefault();
          setOpened((o) => !o);
        },
      }}
      {...props}
      dropdownOpened={opened}
      onDropdownOpen={() => setOpened(true)}
      onDropdownClose={() => setOpened(false)}
    />
  );
}
