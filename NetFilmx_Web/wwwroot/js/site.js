for (const image of document.querySelectorAll('img[data-film-art]')) {
    const hideUnavailableImage = () => { image.hidden = true; };
    image.addEventListener('error', hideUnavailableImage, { once: true });
    if (image.complete && !image.naturalWidth) hideUnavailableImage();
}
