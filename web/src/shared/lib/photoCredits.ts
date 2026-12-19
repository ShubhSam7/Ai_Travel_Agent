/** The landing page's own photos (web/public/photos), each with the credit its licence asks for. */
export interface Photo { src: string; title: string; by: string; license: string; page: string }

const wiki = (file: string) => `https://commons.wikimedia.org/wiki/File:${file}`;
export const PHOTOS = {
  hero: { src: "/photos/hero.jpg", title: "The Himalaya from Jalori Pass, Himachal Pradesh", by: "Sankara Subramanian", license: "CC BY 2.0", page: wiki("A_view_of_the_Himalayas_at_Jalori_pass_Himachal_Pradesh_India.jpg") },
  spiti: { src: "/photos/spiti.jpg", title: "Key Monastery in winter, Spiti", by: "Kulbhushan Singh Suryawanshi", license: "CC BY-SA 4.0", page: wiki("Kee_monastery_Spiti_Valley_(edited).jpg") },
  ridge: { src: "/photos/ridge.jpg", title: "Himalayan range from Jalori Pass", by: "Prabhmeet Singh", license: "CC BY-SA 4.0", page: wiki("Himalayan_range_from_Jalori_Pass.jpg") },
  hampi: { src: "/photos/hampi.jpg", title: "Palm groves and hills, Hampi", by: "Vyacheslav Argenberg", license: "CC BY 4.0", page: wiki("Hampi_Landscape,_Forest,_Karnataka,_India.jpg") },
  munnar: { src: "/photos/munnar.jpg", title: "Tea plantations, Munnar", by: "Rainer Halama", license: "CC BY-SA 4.0", page: wiki("Munnar_Tea_Plantations-WUS07343-Pano.jpg") },
  ghnp: { src: "/photos/ghnp.jpg", title: "Great Himalayan National Park, Kullu", by: "Samir Azad", license: "CC BY-SA 4.0", page: wiki("Great_Himalayan_National_Park,_Kullu,_Himachal.jpg") },
  baspa: { src: "/photos/baspa.jpg", title: "Baspa Valley under snow, Kinnaur", by: "UnpetitproleX", license: "CC BY-SA 4.0", page: wiki("Baspa_Valley_under_snow,_Kinnaur,_Himachal_Pradesh,_India.jpg") },
} satisfies Record<string, Photo>;
