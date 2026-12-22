namespace NetFilmx_Service.Dtos.Category
{
    public class CategoryListDto : ICategoryDto
    {
        private readonly string _englishName;
        private readonly string _polishName;

        public CategoryListDto(string name, int id, string? englishName = null, string? polishName = null)
        {
            Name = name;
            Id = id;
            _englishName = englishName ?? name;
            _polishName = polishName ?? name;
        }

        public int Id { get; }
        public string Name { get; }


        public string GetLocalizedName(string? language) => language == "pl" ? _polishName : _englishName;

    }
}
